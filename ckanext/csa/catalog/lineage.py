import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert

from ckan import model
from ckan.logic import fresh_context
import ckan.plugins.toolkit as tk

from ckanext.csa.catalog.model import lineage as links


INVERSE = {
    "derives_from": "has_derivation", "has_derivation": "derives_from",
    "depends_on": "dependency_of", "dependency_of": "depends_on",
    "child_of": "parent_of", "parent_of": "child_of", "related_to": "related_to",
}
FORWARD = {"has_derivation", "dependency_of", "parent_of", "related_to"}


def relationship_labels():
    return {
        "derives_from": tk._("Derived from"), "has_derivation": tk._("Source for"),
        "depends_on": tk._("Uses"), "dependency_of": tk._("Used by"),
        "child_of": tk._("Child of"), "parent_of": tk._("Parent of"),
        "related_to": tk._("Related to"),
    }


@tk.auth_allow_anonymous_access
def auth_show(context, data_dict):
    tk.check_access("package_show", fresh_context(context), {"id": data_dict.get("id")})
    return {"success": True}


def auth_edit(context, data_dict):
    for key in ("subject_id", "object_id"):
        tk.check_access("package_update", fresh_context(context), {"id": data_dict.get(key)})
    return {"success": True}


def _dataset(context, identifier):
    package = tk.get_action("package_show")(fresh_context(context), {"id": identifier})
    if package["type"] != "dataset" or package["state"] != "active":
        raise tk.ObjectNotFound(tk._("Choose an active dataset."))
    return package


def _write(context, data, operation):
    kind = data.get("relation_type")
    if not isinstance(kind, str) or kind not in INVERSE:
        raise tk.ValidationError({"relation_type": [tk._("Choose a relationship type.")]})
    for key in ("subject_id", "object_id"):
        if not isinstance(data.get(key), str) or not data[key]:
            raise tk.ValidationError({key: [tk._("Choose a related dataset.")]})
    tk.check_access("csa_lineage_" + operation, context, data)
    source = _dataset(context, data["subject_id"])["id"]
    target = _dataset(context, data["object_id"])["id"]
    if source == target:
        raise tk.ValidationError({"object_id": [tk._("Choose a different dataset.")]})
    if kind not in FORWARD:
        source, target, kind = target, source, INVERSE[kind]
    if kind == "related_to":
        source, target = sorted((source, target))
    identity = {"source_id": source, "target_id": target, "relation_type": kind}
    where = sa.and_(*(links.c[key] == value for key, value in identity.items()))
    values = {}
    if operation != "delete":
        description = data.get("description", {})
        if (not isinstance(description, dict) or set(description) - {"en", "fr"}
                or any(not isinstance(value, str) for value in description.values())):
            raise tk.ValidationError({"description": ["Expected English/French text."]})
        if any(len(value) > 4000 for value in description.values()):
            raise tk.ValidationError({"description": [tk._("Descriptions must be 4,000 characters or fewer.")]})
        values = {"description_" + lang: description.get(lang, "").strip() for lang in ("en", "fr")}
    if operation == "create":
        statement = insert(links).values(**identity, **values).on_conflict_do_nothing()
    elif operation == "update":
        statement = links.update().where(where).values(**values)
    else:
        statement = links.delete().where(where)
    session = context["session"]
    try:
        row = session.execute(statement.returning(*links.c)).mappings().first()
        if row is None and operation != "create":
            raise tk.ObjectNotFound(tk._("The dataset or relationship no longer exists. Reload this page and try again."))
        result = dict(row) if row else None
        if not context.get("defer_commit"):
            session.commit()
        return result
    except Exception:
        session.rollback()
        raise


def csa_lineage_create(context, data_dict):
    return _write(context, data_dict, "create")


def csa_lineage_update(context, data_dict):
    return _write(context, data_dict, "update")


def csa_lineage_delete(context, data_dict):
    return _write(context, data_dict, "delete")


@tk.side_effect_free
def csa_lineage_list(context, data_dict):
    tk.check_access("csa_lineage_list", context, data_dict)
    package = _dataset(context, data_dict.get("id"))
    rows = context["session"].execute(sa.select(links).where(sa.or_(
        links.c.source_id == package["id"], links.c.target_id == package["id"],
    ))).mappings()
    result = []
    for row in rows:
        outgoing = row["source_id"] == package["id"]
        other = row["target_id"] if outgoing else row["source_id"]
        try:
            related = _dataset(context, other)
        except (tk.NotAuthorized, tk.ObjectNotFound):
            continue
        result.append({
            "object_id": other, "name": related["name"], "title": tk.h.dataset_display_name(related),
            "relation_type": row["relation_type"] if outgoing else INVERSE[row["relation_type"]],
            "description": {lang: row["description_" + lang] for lang in ("en", "fr")},
        })
    return sorted(result, key=lambda row: (row["relation_type"], row["title"].casefold()))


def editor_rows(package):
    rows = tk.get_action("csa_lineage_list")({"user": tk.g.user}, {"id": package["id"]})
    labels = relationship_labels()
    for row in rows:
        row["label"] = labels[row["relation_type"]]
        row["editable"] = tk.h.check_access("csa_lineage_update", {
            "subject_id": package["id"], "object_id": row["object_id"],
        })
    return sorted(rows, key=lambda row: (row["label"], row["title"].casefold()))


def editor_choices(package):
    choices, start = [], 0
    while True:
        result = tk.get_action("package_search")({"user": tk.g.user}, {
            "fq": "type:dataset", "include_private": True,
            "sort": "id asc", "rows": 1000, "start": start,
        })
        for related in result["results"]:
            if related["id"] != package["id"] and tk.h.check_access("package_update", {"id": related["id"]}):
                choices.append((related["id"], tk.h.dataset_display_name(related)))
        start += len(result["results"])
        if not result["results"] or start >= result["count"]:
            return sorted(choices, key=lambda choice: choice[1].casefold())


def graph(package, depth, direction):
    context = {"user": tk.g.user}
    packages = {package["id"]: package}
    visible, frontier = {package["id"]}, {package["id"]}
    truncated = False
    for _ in range(depth):
        if direction == "upstream":
            condition = sa.and_(links.c.target_id.in_(frontier), links.c.relation_type != "related_to")
        elif direction == "downstream":
            condition = sa.and_(links.c.source_id.in_(frontier), links.c.relation_type != "related_to")
        else:
            condition = sa.or_(links.c.source_id.in_(frontier), links.c.target_id.in_(frontier))
        rows = model.Session.execute(sa.select(links).where(condition).order_by(
            links.c.source_id, links.c.target_id, links.c.relation_type,
        )).mappings()
        following = set()
        for row in rows:
            other = row["target_id"] if row["source_id"] in frontier else row["source_id"]
            if other in visible:
                continue
            if other not in packages:
                try:
                    packages[other] = _dataset(context, other)
                except (tk.NotAuthorized, tk.ObjectNotFound):
                    packages[other] = None
            if packages[other] is None:
                continue
            if len(visible) == 100:
                truncated = True
                break
            visible.add(other)
            following.add(other)
        if truncated or not following:
            break
        frontier = following

    labels = relationship_labels()
    nodes = {}
    for identifier in sorted(visible, key=lambda key: tk.h.dataset_display_name(packages[key]).casefold()):
        pkg = packages[identifier]
        node_id = "package:" + identifier
        nodes[node_id] = {
            "id": node_id, "title": tk.h.dataset_display_name(pkg), "type": tk._("Dataset"),
            "url": tk.h.url_for("dataset.read", id=pkg["name"]), "is_center": identifier == package["id"],
            "summary": str(tk.h.markdown_extract(tk.h.get_translated(pkg, "notes") or "", 150)),
            "relationships": [],
        }
    condition = sa.and_(links.c.source_id.in_(visible), links.c.target_id.in_(visible))
    if direction != "both":
        condition = sa.and_(condition, links.c.relation_type != "related_to")
    edges = []
    for row in model.Session.execute(sa.select(links).where(condition)).mappings():
        source, target = "package:" + row["source_id"], "package:" + row["target_id"]
        kind = row["relation_type"]
        lang = next((lang for lang in dict.fromkeys((tk.h.lang(), "en", "fr"))
                     if row.get("description_" + lang)), None)
        edges.append({
            "id": ":".join((source, target, kind)), "source": source, "target": target,
            "label": labels[kind], "relation_type": kind, "directed": kind != "related_to",
            "description": row["description_" + lang] if lang else "", "description_lang": lang,
        })
        nodes[source]["relationships"].append({"label": labels[kind], "title": nodes[target]["title"]})
        nodes[target]["relationships"].append({"label": labels[INVERSE[kind]], "title": nodes[source]["title"]})
    edges.sort(key=lambda edge: (nodes[edge["source"]]["title"], edge["label"], nodes[edge["target"]]["title"]))
    return {"nodes": nodes, "edges": edges, "truncated": truncated}
