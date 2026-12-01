"""Flask views for the data catalogue."""
from __future__ import annotations

from datetime import date

from flask import Blueprint, Response

import ckan.plugins.toolkit as tk
from ckan.plugins.toolkit import _, h, request

from ckanext.csa.catalog import report
from ckanext.csa.catalog import lineage
from ckanext.csa.catalog import status as governance

blueprint = Blueprint("csa_catalog", __name__)

REPORT_FORMATS = {
    "csv": "text/csv; charset=utf-8",
    "html": "text/html; charset=utf-8",
}


@blueprint.route("/business-glossary")
def business_glossary():
    return tk.render("content/business_glossary.html")


@blueprint.route("/dataset/<id>/lineage")
def dataset_lineage(id):
    try:
        pkg = tk.get_action("package_show")({"user": tk.g.user}, {"id": id})
    except tk.ObjectNotFound:
        return tk.abort(404, _("Dataset not found"))
    except tk.NotAuthorized:
        return tk.abort(403, _("Unauthorized to read dataset"))
    if pkg["type"] != "dataset" or pkg["state"] != "active":
        return tk.abort(404, _("Dataset not found"))
    try:
        depth = int(request.args.get("depth", "2"))
    except ValueError:
        return tk.abort(400, _("Invalid lineage options."))
    direction = request.args.get("direction", "both")
    view = request.args.get("view", "graph")
    if (depth not in range(1, 5) or direction not in ("both", "upstream", "downstream")
            or view not in ("graph", "list")):
        return tk.abort(400, _("Invalid lineage options."))
    return tk.render("package/lineage.html", {
        "pkg_dict": pkg, "dataset_type": pkg["type"],
        "lineage": lineage.graph(pkg, depth, direction),
        "depth": depth, "direction": direction, "view": view,
    })


def _require_sysadmin():
    if not (tk.g.userobj and tk.g.userobj.sysadmin):
        return tk.abort(403, _("Need to be system administrator to administer"))


@blueprint.route("/dataset/<id>/relationships", methods=["GET", "POST"])
def dataset_relationships(id):
    context = {"user": tk.g.user}
    try:
        pkg = tk.get_action("package_show")(context, {"id": id})
        tk.check_access("package_update", context, {"id": pkg["id"]})
    except tk.ObjectNotFound:
        return tk.abort(404, _("Dataset not found"))
    except tk.NotAuthorized:
        return tk.abort(403, _("Unauthorized to update dataset"))

    labels = lineage.relationship_labels()
    error = None
    posted = request.form if request.method == "POST" else {}
    if request.method == "POST":
        from ckan.config.middleware.flask_app import csrf
        if tk.config.get("WTF_CSRF_ENABLED"):
            csrf.protect()
        operation = posted.get("operation")
        kind = posted.get("relation_type")
        description = {lang: posted.get("description_" + lang, "").strip() for lang in ("en", "fr")}
        try:
            if operation not in ("add", "save", "remove") or kind not in labels:
                raise ValueError(_("Choose a relationship type."))
            if not posted.get("object_id"):
                raise ValueError(_("Choose a related dataset."))
            related = tk.get_action("package_show")({"user": tk.g.user}, {"id": posted["object_id"]})
            if related["id"] == pkg["id"]:
                raise ValueError(_("Choose a different dataset."))
            if related["type"] != "dataset" or related["state"] != "active":
                raise ValueError(_("Choose an active dataset."))
            if operation != "remove" and any(len(value) > 4000 for value in description.values()):
                raise ValueError(_("Descriptions must be 4,000 characters or fewer."))
            data = {"subject_id": pkg["id"], "object_id": related["id"], "relation_type": kind}
            if operation != "remove":
                data["description"] = description
            action = {"add": "create", "save": "update", "remove": "delete"}[operation]
            result = tk.get_action("csa_lineage_" + action)({"user": tk.g.user}, data)
            if operation == "add" and not result:
                raise ValueError(_("This relationship already exists. Edit its description below."))
        except (ValueError, tk.ValidationError) as exc:
            error = str(exc) if isinstance(exc, ValueError) else _("Could not save the relationship. Check the supplied values.")
        except tk.ObjectNotFound:
            error = _("The dataset or relationship no longer exists. Reload this page and try again.")
        except tk.NotAuthorized:
            return tk.abort(403, _("You need permission to edit both datasets."))
        else:
            h.flash_success(_("Relationship removed.") if operation == "remove" else _("Relationship saved."))
            return tk.redirect_to("csa_catalog.dataset_relationships", id=pkg["name"])

    return tk.render("package/relationships.html", {
        "pkg_dict": pkg, "dataset_type": pkg["type"], "rows": lineage.editor_rows(pkg),
        "choices": lineage.editor_choices(pkg), "labels": labels, "posted": posted, "error": error,
    }), 400 if error else 200


@blueprint.route("/dataset/<id>/governance-status", methods=["POST"])
def update_governance_status(id):
    """Set a dataset's governance status from its sidebar."""
    context = {"user": tk.g.user}
    try:
        tk.check_access("package_update", context, {"id": id})
    except tk.NotAuthorized:
        return tk.abort(403, _("Unauthorized to update dataset"))

    value = (request.form.get(governance.FIELD_NAME) or "").strip()
    if not value or governance.get_status(value) is None:
        return tk.abort(400, _("Invalid governance status."))

    try:
        pkg = tk.get_action("package_patch")(
            context, {"id": id, governance.FIELD_NAME: value}
        )
    except tk.ObjectNotFound:
        return tk.abort(404, _("Dataset not found"))
    except tk.ValidationError as exc:
        details = "; ".join(f"{key}: {msg}" for key, msg in exc.error_summary.items())
        h.flash_error(_("Could not update the governance status: %s") % details)
        return tk.redirect_to("dataset.read", id=id)

    h.flash_success(_("Governance status updated."))
    return tk.redirect_to("dataset.read", id=pkg["name"])


@blueprint.route("/ckan-admin/reports")
def reports():
    """Administrator landing page for the catalogue reports."""
    _require_sysadmin()
    return tk.render("admin/reports.html", {"statuses": governance.all_statuses()})


@blueprint.route("/ckan-admin/reports/status.<fmt>")
def status_report(fmt):
    """The dataset status report as CSV or HTML."""
    _require_sysadmin()
    if fmt not in REPORT_FORMATS:
        return tk.abort(404, _("Unknown report format"))

    lang = h.lang()
    today = date.today().isoformat()
    title = _("Dataset status report")
    site_title = tk.config.get("ckan.site_title") or ""
    subtitle = _("Generated on {date} from {site}").format(date=today, site=site_title)
    headers = report.ReportHeaders(
        title=_("Name of the dataset"),
        status=_("Status"),
        steward=_("Data steward"),
        url=_("URL"),
    )
    rows = report.collect_rows(
        tk.g.user, lang, lambda name: h.url_for("dataset.read", id=name, qualified=True)
    )
    summary = report.summarize(rows, lang, _("Not set"))
    filename = f"dataset-status-report-{today}.{fmt}"

    if fmt == "csv":
        body = report.render_csv(rows, headers)
        disposition = "attachment"
    else:
        body = tk.render(
            "catalog/report_status.html",
            {
                "title": title,
                "subtitle": subtitle,
                "headers": headers,
                "rows": rows,
                "summary": summary,
                "total": len(rows),
            },
        )
        disposition = "inline"

    return Response(
        body,
        mimetype=REPORT_FORMATS[fmt],
        headers={"Content-Disposition": f'{disposition}; filename="{filename}"'},
    )
