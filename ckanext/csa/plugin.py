import json
import os
import inspect
from typing import Union

from flask import Blueprint
import ckan.plugins as p
import ckan.plugins.toolkit as tk
from ckan.lib.plugins import DefaultTranslation
from ckan.plugins.toolkit import _, request
from ckanext.bulk.interfaces import IBulk

from ckanext.csa import helpers, loader, validators, bulk_entity_managers
from ckanext.csa.catalog import status as catalog_status
from ckanext.csa.catalog import views as catalog_views


class CsaPlugin(p.SingletonPlugin, DefaultTranslation):
    p.implements(p.IConfigurer)
    p.implements(p.IPackageController)
    p.implements(p.ITemplateHelpers)
    p.implements(p.IFacets)
    p.implements(p.ITranslation)
    p.implements(p.IBlueprint)
    p.implements(p.IValidators)
    p.implements(IBulk, inherit=True)

    _field_descriptions = None

    def _load_field_descriptions(self, config):
        """
        Loads field descriptions from a json file, and stores it in the CsaPlugin object
        *used for JS field_descriptions
        """
        if self._field_descriptions is not None:
            return
        CsaPlugin._field_descriptions = {}
        file = "ckanext.csa:field_descriptions.json"
        for preset in self._load_files(file)["descriptions"]:
            CsaPlugin._field_descriptions[preset["field_name"]] = preset["description"]

    def _load_files(self, url):
        """
        Given a path like "ckanext.csa:test.json"
        find the second part relative to the import path of the first
        *used for JS field_descriptions
        """
        module, file_name = url.split(":", 1)
        try:
            # __import__ has an odd signature
            m = __import__(module, fromlist=[""])
        except ImportError:
            return
        p = os.path.join(os.path.dirname(inspect.getfile(m)), file_name)
        if os.path.exists(p):
            # watch_file(p)
            return loader.load(open(p))

    # IpackageController
    def before_dataset_search(self, search_params):
        """Extensions will receive a dictionary with the query parameters,
        and should return a modified (or not) version of it.
        """
        query_fields = ""
        # get current language
        try:
            current_lang = request.environ["CKAN_LANG"]
        except TypeError as err:
            if err.message == (
                "No object (name: request) has been registered " "for this thread"
            ):
                current_lang = "en"
            else:
                raise
        except (KeyError, RuntimeError):
            current_lang = "en"

        # Dismax search term for French
        if current_lang == "fr":
            query_fields = "title_fr^8 text_french^4 title^2 text"
        # code below to potentially search equal parameters English, although currently defaults to CKAN core search
        # else if current_lang == 'en':
        #     query_fields = 'title^8 text^4 title_fr^2 text_french'

        if query_fields:
            search_params["qf"] = query_fields

        return search_params

    def after_dataset_search(self, search_results, data_dict):
        return search_results

    # Implements bilingual searching
    def before_dataset_index(self, pkg_dict):
        pkg_dict["subject"] = json.loads(pkg_dict.get("subject", "[]"))
        pkg_dict["project"] = json.loads(pkg_dict.get("project", "[]"))

        kw = json.loads(pkg_dict.get("extras_keywords", "{}"))
        pkg_dict["keywords_en"] = kw.get("en", [])
        pkg_dict["keywords_fr"] = kw.get("fr", [])

        notes = json.loads(pkg_dict.get("extras_notes_translated", "{}"))
        pkg_dict["notes_en"] = notes.get("en", "")
        pkg_dict["notes_fr"] = notes.get("fr", "")

        titles = json.loads(pkg_dict.get("title_translated", "{}"))
        pkg_dict["title_fr"] = titles.get("fr", "")
        pkg_dict["title_string"] = titles.get("en", "")

        validated_data_dict = json.loads(pkg_dict.get("validated_data_dict"))
        # An unset preview field also disables the public preview link.
        pkg_dict["preview"] = "True" if pkg_dict.get("preview") == "True" else "False"
        res_name_fr = []
        if validated_data_dict:
            resources = validated_data_dict.get("resources")
            for resource in resources:
                res_name_fr_temp = resource.get("name_translated", {}).get("fr")
                if res_name_fr_temp:
                    res_name_fr.append(res_name_fr_temp)
        pkg_dict["res_name_fr"] = res_name_fr

        return pkg_dict

    # IConfigurer
    def update_config(self, config_):
        # Add template and resource directories to access custom html/css files
        # Further documentation available in the CKAN official documentation
        tk.add_template_directory(config_, "templates")
        tk.add_public_directory(config_, "public")
        tk.add_resource("fanstatic", "csa")
        self._load_field_descriptions("test")

    def get_helpers(self):
        # Helpers for templates
        # Taken from helpers.py file
        return {
            "csa_normalize_strip_accents": helpers.normalize_strip_accents,
            "get_license": helpers.get_license,
            "csa_date_only": helpers.csa_date_only,
            "csa_get_translated_t": helpers.get_translated_t,
            "csa_get_field_descriptions": helpers.csa_get_field_descriptions,
            "csa_get_field_description": helpers.csa_get_field_description,
            "get_translated_t": helpers.get_translated_t,
            "header_embeds_exists": helpers.header_embeds_exists,
            "footer_embeds_exists": helpers.footer_embeds_exists,
            "csa_spotlight": helpers.csa_spotlight,
            "csa_community_spotlight": helpers.csa_community_spotlight,
            "csa_bilingual_text": helpers.csa_bilingual_text,
            "csa_bilingual_get": helpers.csa_bilingual_get,
        }

    # IFacets

    def dataset_facets(self, facets_dict, package_type):
        # facets_dict['division'] = p.toolkit._('Division')
        facets_dict.update(
            {
                "portal_type": _("Data or information"),
                "collection": _("Collection type"),
                "science_admin": _("Science or management"),
                "keywords_en": _("Keywords"),
                "keywords_fr": _("Keywords"),
                "keywords": _("Keywords"),
                "project": _("CSA Science category"),
                "res_format": _("Format"),
                "preview": _("Preview"),
                "frequency": _("Maintenance and update frequency"),
                "topic_category": _("Topic categories"),
                "spatial_representation_type": _("Spatial representation type"),
                "fgp_viewer": _("Map viewer"),
                "ready_to_publish": _("Record status"),
                "imso_approval": _("IMSO approval"),
                "jurisdiction": _("Jurisdiction"),
                "vocab_project": _("Project"),
            }
        )
        return facets_dict

    def group_facets(self, facets_dict, group_type, package_type):
        facets_dict.update(
            {
                "portal_type": _("Portal type"),
                "collection": _("Collection type"),
                "science_admin": _("Data category"),
                "keywords_en": _("Keywords"),
                "keywords_fr": _("Keywords"),
                "keywords": _("Keywords"),
                "subject": _("Subject"),
                "res_format": _("Format"),
                "res_type": _("Resource type"),
                "frequency": _("Maintenance and update frequency"),
                "topic_category": _("Topic Categories"),
                "spatial_representation_type": _("Spatial representation type"),
                "fgp_viewer": _("Map viewer"),
                "ready_to_publish": _("Record status"),
                "imso_approval": _("IMSO approval"),
                "jurisdiction": _("Jurisdiction"),
            }
        )
        return facets_dict

    def organization_facets(self, facets_dict, organization_type, package_type):
        facets_dict.update(
            {
                "portal_type": _("Portal type"),
                "collection": _("Collection type"),
                "science_admin": _("Data category"),
                "keywords_en": _("Keywords"),
                "keywords_fr": _("Keywords"),
                "keywords": _("Keywords"),
                "subject": _("Subject"),
                "res_format": _("Format"),
                "res_type": _("Resource type"),
                "frequency": _("Maintenance and update frequency"),
                "topic_category": _("Topic categories"),
                "spatial_representation_type": _("Spatial representation type"),
                "fgp_viewer": _("Map viewer"),
                "ready_to_publish": _("Record status"),
                "imso_approval": _("IMSO approval"),
                "jurisdiction": _("Jurisdiction"),
            }
        )
        return facets_dict

    # IBlueprint
    def get_blueprint(self) -> Union[list[Blueprint], Blueprint]:
        bp = Blueprint("csa", self.__module__)

        @bp.route("/")
        def index():
            """
            Renders the home landing page.
            """
            return tk.render("home/index.html")

        @bp.route("/API")
        def api_help():
            """
            Renders a help page for the API.
            """
            return tk.render("content/api.html")

        @bp.route("/search-tips")
        def search_tips():
            """
            Renders the search tips page.
            """
            return tk.render("content/search_tips.html")

        @bp.route("/ckan-admin/spotlight", methods=["GET", "POST"])
        def spotlight_admin():
            """Manage the homepage spotlight sections."""
            if not (tk.g.userobj and tk.g.userobj.sysadmin):
                return tk.abort(
                    403, _("Need to be system administrator to administer"))

            spotlight = helpers.csa_spotlight()
            community = helpers.csa_community_spotlight()
            status = 200
            if request.method == "POST":
                spotlight = helpers.parse_spotlight(request.form, "spotlight")
                community = helpers.parse_spotlight(request.form, "community")
                try:
                    helpers.validate_spotlight_urls(spotlight + community)
                except ValueError as exc:
                    tk.h.flash_error(str(exc))
                    status = 400
                else:
                    helpers.save_spotlight(spotlight)
                    helpers.save_community_spotlight(community)
                    tk.h.flash_success(_("Spotlight sections updated."))
                    return tk.redirect_to("csa.spotlight_admin")

            return tk.render("admin/spotlight.html", {
                "spotlight": spotlight,
                "community": community,
            }), status

        @bp.route("/dataset/<id>/spotlight", methods=["GET", "POST"])
        def dataset_spotlight(id):
            context = {"user": tk.g.user}
            try:
                pkg = tk.get_action("package_show")(context, {"id": id})
                tk.check_access("package_update", context, {"id": pkg["id"]})
            except tk.ObjectNotFound:
                return tk.abort(404, _("Dataset not found"))
            except tk.NotAuthorized:
                return tk.abort(403, _("Unauthorized to update dataset"))

            community = helpers.csa_community_spotlight(pkg["id"])
            status = 200
            if request.method == "POST":
                from ckan.config.middleware.flask_app import csrf
                if tk.config.get("WTF_CSRF_ENABLED"):
                    csrf.protect()
                community = helpers.parse_spotlight(request.form, "community")
                try:
                    helpers.validate_spotlight_urls(community)
                except ValueError as exc:
                    tk.h.flash_error(str(exc))
                    status = 400
                else:
                    helpers.save_community_spotlight(community, pkg["id"])
                    tk.h.flash_success(_("Community spotlight updated."))
                    return tk.redirect_to("csa.dataset_spotlight", id=pkg["name"])

            return tk.render("package/spotlight.html", {
                "pkg_dict": pkg,
                "dataset_type": pkg["type"],
                "community": community,
            }), status

        return bp

    # IValidators
    def get_validators(self):
        """
        Returns a dictionary of custom validators.
        """
        return {
            'canada_validate_generate_uuid':
                validators.canada_validate_generate_uuid,
            'canada_tags': validators.canada_tags,
            'geojson_validator': validators.geojson_validator,
            'email_validator': validators.email_validator,
            'canada_copy_from_org_name':
                validators.canada_copy_from_org_name,
            'canada_non_related_required':
                validators.canada_non_related_required,
            'if_empty_set_to':
                validators.if_empty_set_to,
        }

    # Unused interfaces, but required by the plugin system.

    def before_dataset_view(self, pkg_dict):
        return pkg_dict

    def read(self, entity):
        return entity

    def create(self, entity):
        return entity

    def edit(self, entity):
        return entity

    def delete(self, entity):
        return entity

    def after_dataset_create(self, context, pkg_dict):
        return pkg_dict

    def after_dataset_update(self, context, pkg_dict):
        return pkg_dict

    def after_dataset_delete(self, context, pkg_dict):
        return pkg_dict

    def after_dataset_show(self, context, pkg_dict):
        return pkg_dict

    # IBulk
    def register_entity_manager(self, default_entity_managers):
        """
        Register custom entity manager with scheming integration.

        This replaces the default dataset entity manager with our custom
        SchemingDatasetEntityManager that provides schema-aware field detection
        and proper labels for choice fields.
        """
        default_entity_managers['dataset'] = bulk_entity_managers.SchemingDatasetEntityManager
        return default_entity_managers


class CsaCatalogPlugin(CsaPlugin):
    """
    The internal CSA data catalogue: the public theme plus administrative
    features (governance status, status reports, search export placement).

    Deploy it *instead of* ``csa``, never alongside it: it re-registers the
    parent's helpers, facets and routes, and CKAN's SingletonPlugin would hand
    this class the parent's instance if both were loaded.
    """

    p.implements(p.IClick)
    p.implements(p.IConfigDeclaration)
    p.implements(p.IActions)
    p.implements(p.IAuthFunctions)

    def get_actions(self):
        from ckanext.csa.catalog import lineage
        return {name: getattr(lineage, name) for name in (
            "csa_lineage_create", "csa_lineage_update", "csa_lineage_delete", "csa_lineage_list",
        )}

    def get_auth_functions(self):
        from ckanext.csa.catalog import lineage
        return {
            "csa_lineage_create": lineage.auth_edit, "csa_lineage_update": lineage.auth_edit,
            "csa_lineage_delete": lineage.auth_edit, "csa_lineage_list": lineage.auth_show,
        }

    def get_commands(self):
        from ckanext.csa.catalog.cli import catalog
        return [catalog]

    def declare_config_options(self, declaration, key):
        options = key.ckanext.csa.retention
        declaration.declare(options.timezone, "UTC")
        declaration.declare(options.fallback_email, "")

    # IConfigurer
    def update_config(self, config_):
        super().update_config(config_)
        # Added after the parent's directory, so it is searched first and the
        # catalogue templates can ckan_extends the public ones.
        tk.add_template_directory(config_, "catalog/templates")

    # ITranslation
    def i18n_domain(self):
        # DefaultTranslation derives the domain from the entry point name
        # (csa_catalog); the .mo files are shared with the parent.
        return "ckanext-csa"

    # ITemplateHelpers
    def get_helpers(self):
        helpers_ = super().get_helpers()
        helpers_.update({
            "csa_governance_status": catalog_status.get_status,
            "csa_governance_statuses": catalog_status.all_statuses,
        })
        return helpers_

    # IValidators
    def get_validators(self):
        from ckanext.csa.catalog import retention
        validators_ = super().get_validators()
        validators_["csa_catalog_default"] = catalog_status.default_status
        validators_["csa_retention_date"] = retention.retention_date
        validators_["csa_retention_end"] = retention.retention_end
        return validators_

    # IFacets
    def dataset_facets(self, facets_dict, package_type):
        facets_dict = super().dataset_facets(facets_dict, package_type)
        facets_dict["governance_status"] = _("Governance status")
        return facets_dict

    def group_facets(self, facets_dict, group_type, package_type):
        facets_dict = super().group_facets(facets_dict, group_type, package_type)
        facets_dict["governance_status"] = _("Governance status")
        return facets_dict

    def organization_facets(self, facets_dict, organization_type, package_type):
        facets_dict = super().organization_facets(
            facets_dict, organization_type, package_type)
        facets_dict["governance_status"] = _("Governance status")
        return facets_dict

    # IBlueprint
    def get_blueprint(self):
        return [super().get_blueprint(), catalog_views.blueprint]
