"""D-098 (Michael, 11 Dec): the change history of PARIS Settings is the owner's alone.

Frappe keeps a Version row (the whole change: old and new values) for every save of a doctype with track_changes 1. A System Manager reads every
Version row, whatever the document is (proven in F9's CI: a System Manager who is not the owner, with the owner designated, read every Version row of
PARIS Settings through frappe.get_list("Version", ...)), and the form of a document shows its last versions to whoever opens it (docinfo, read with
get_all, so without any permission check on Version). The history of PARIS Settings shows every owner-only setting as it was, who changed it and the
reason, so it is closed to everybody but the designated owner (before an owner is designated: Administrator, D-033), on every route:
- list / value / count / group-by queries: permission_query_conditions on Version (Frappe applies it to Administrator too);
- one row by name: has_permission on Version (Frappe skips it for Administrator: the route guard below covers him, D-036);
- no share of such a row (DocShare validate), by anybody: a share would open it past both of the above;
- the route guard (before_request, and after_auth for API key / token requests): a request about Version that names a guarded doctype in any
  parameter or the path, or names a Version row of one;
- the form: getdoc / get_docinfo / the activity timeline of a guarded document answer without versions (override_whitelisted_methods), for
  every non-owner, the accountant who may open PARIS Settings included.
Who may read the documents themselves does not change. The has_permission hook only refuses (True = no objection, Frappe 16).

GUARDED lists the doctypes whose history is the owner's. The other PARIS doctypes with track_changes 1 were measured by tests/paris/
dvg_runtime_attacks.py: their history shows nothing that the documents themselves do not show to the same readers (docs/features/DVG.md)."""
import json
from urllib.parse import unquote

import frappe
from frappe import _
from frappe.utils import cstr

GUARDED = ("PARIS Settings",)
VERSION_PREFIXES = ("/api/resource/Version", "/api/v1/resource/Version", "/api/v2/document/Version", "/api/v2/doctype/Version")
DOCINFO_METHODS = ("frappe.desk.form.load.getdoc", "frappe.desk.form.load.get_docinfo", "frappe.desk.form.activity.get_activity_timeline")
CODE = "VERSION_HISTORY"


def _owner_view(user):
    from paris_erp.owner import is_owner, owner_account

    return bool(is_owner(user)) or (user == "Administrator" and not owner_account())


def _refuse():
    frappe.local.message_log = []
    frappe.throw(_("[{0}] The change history of the PARIS settings is open to the owner only.").format(CODE), frappe.PermissionError,
                 title=_("PARIS owner"))


# ================================================================ queries and documents
def q_version(user=None, doctype=None):
    """permission_query_conditions of Version: no row of a guarded doctype for anyone but the owner (Administrator included)."""
    if _owner_view(user or frappe.session.user):
        return ""
    return "ifnull(`tabVersion`.`ref_doctype`, '') not in ({0})".format(", ".join(frappe.db.escape(x) for x in GUARDED))


def version_permission(doc, ptype=None, user=None, **kwargs):
    """has_permission of Version (Frappe 16: True = no objection, False = refuse). Administrator skips it: the route guard."""
    if doc is None or not hasattr(doc, "get"):
        return True
    if doc.get("ref_doctype") in GUARDED and not _owner_view(user or frappe.session.user):
        return False
    return True


def guard_share(doc, method=None):
    """DocShare validate: a Version row of a guarded doctype is never shared, by anybody (a share opens a document even when the has_permission
    hook refuses, and adds the row to lists past the query condition: proven in F9 / F11 CI). The owner reads his history without a share."""
    if cstr(doc.get("share_doctype")) != "Version" or not doc.get("share_name"):
        return
    if frappe.db.get_value("Version", doc.get("share_name"), "ref_doctype") in GUARDED:
        _refuse()


# ================================================================ the form (docinfo and the activity timeline read Version with get_all)
def _version_names(doctype, name):
    if not name:
        return set()
    return set(frappe.get_all("Version", filters={"ref_doctype": doctype, "docname": cstr(name)}, pluck="name", limit_page_length=0))


def _is_version_entry(item, names):
    if not isinstance(item, dict):
        return False
    for k in ("doctype", "type", "activity_type", "kind", "source", "reference_doctype"):
        if cstr(item.get(k)).strip().lower() in ("version", "versions"):
            return True
    return bool(names) and any(n in json.dumps(item, default=str) for n in names)


def _drop_versions(obj, names):
    """Every entry of the answer that is a Version row of the document (by its name, or marked as a version) is removed; keys named after
    versions are emptied. Everything else of the answer is kept as it is."""
    if isinstance(obj, dict):
        for k in list(obj):
            if "version" in cstr(k).lower():
                obj[k] = [] if isinstance(obj[k], (list, tuple)) else None
            else:
                obj[k] = _drop_versions(obj[k], names)
        return obj
    if isinstance(obj, list):
        return [_drop_versions(x, names) for x in obj if not _is_version_entry(x, names)]
    return obj


def _hidden_here(doctype, user=None):
    return doctype in GUARDED and not _owner_view(user or frappe.session.user)


def strip_docinfo(doctype, name=None, user=None):
    """Remove the versions of a guarded document from the docinfo of this response, for anyone but the owner."""
    if not _hidden_here(doctype, user):
        return
    response = getattr(frappe.local, "response", None) or {}
    if isinstance(response.get("docinfo"), dict):
        response["docinfo"] = _drop_versions(response["docinfo"], _version_names(doctype, name or doctype))


def _doc_arg(kwargs):
    fd = frappe.local.form_dict or {}
    dt, name, doc = kwargs.get("doctype") or fd.get("doctype"), kwargs.get("name") or fd.get("name"), kwargs.get("doc") or fd.get("doc")
    if doc is not None and not dt:
        if isinstance(doc, str):
            try:
                doc = json.loads(doc)
            except ValueError:
                doc = None
        if hasattr(doc, "get"):
            dt, name = doc.get("doctype"), doc.get("name")
    return (dt if isinstance(dt, str) else None), (cstr(name) if name not in (None, "") else None)


def _doctype_arg(kwargs):
    return _doc_arg(kwargs)[0]


@frappe.whitelist(methods=["GET", "POST"])
def getdoc(**kwargs):
    from paris_erp import overrides

    out = overrides._guarded_original(DOCINFO_METHODS[0], kwargs)
    strip_docinfo(*_doc_arg(kwargs))
    return out


@frappe.whitelist(methods=["GET", "POST"])
def get_docinfo(**kwargs):
    from paris_erp import overrides

    out = overrides._guarded_original(DOCINFO_METHODS[1], kwargs)
    strip_docinfo(*_doc_arg(kwargs))
    return out


@frappe.whitelist(methods=["GET", "POST"])
def get_activity_timeline(**kwargs):
    """Frappe 16's form timeline lists the versions of the document (frappe.desk.form.activity.get_version_activities, read with get_all)."""
    from paris_erp import overrides

    out = overrides._guarded_original(DOCINFO_METHODS[2], kwargs)
    dt, name = _doc_arg(kwargs)
    if _hidden_here(dt):
        out = _drop_versions(out, _version_names(dt, name or dt))
        strip_docinfo(dt, name)
    return out


# ================================================================ the route guard
def _about_version(path, fd):
    from paris_erp import blind

    if path.startswith(VERSION_PREFIXES):
        return True
    return "Version" in blind._doctypes_named(fd) or blind._doctype_of(path, fd) == "Version"


def _texts(path, fd):
    out = [unquote(path or "")]
    for v in (fd or {}).values():
        if isinstance(v, str):
            out.append(v)
        elif isinstance(v, (list, dict)):
            out.append(json.dumps(v, default=str))
    return out


def _names(path, fd):
    """Every text that may name a Version row: the path segment after the doctype and each short string parameter."""
    names = []
    for prefix in VERSION_PREFIXES:
        if path.startswith(prefix + "/"):
            names.append(unquote(path[len(prefix) + 1:].split("/")[0]))
    names += [v.strip() for v in (fd or {}).values() if isinstance(v, str) and 0 < len(v.strip()) <= 140]
    return [n for n in dict.fromkeys(names) if n and n != "Version"]


def refuse_request(user, path, fd, method=None):
    """A request about Version (any route form) that names a guarded doctype, or a Version row of one, for anyone but the owner, Administrator
    included (he skips the has_permission hook)."""
    if not user or user == "Guest":
        return
    path = path or ""
    fd = fd or {}
    if not _about_version(path, fd) or _owner_view(user):
        return
    text = " ".join(_texts(path, fd)).lower()
    if any(dt.lower() in text for dt in GUARDED):
        _refuse()
    for n in _names(path, fd):
        if frappe.db.get_value("Version", n, "ref_doctype") in GUARDED:
            _refuse()


def before_request():
    request = getattr(frappe.local, "request", None)
    if request is None:
        return
    try:
        user = frappe.session.user
    except AttributeError:
        return
    path = getattr(request, "path", "") or ""
    fd = frappe.local.form_dict or {}
    if path.startswith(("/api/", "/printview", "/app/")) or fd.get("cmd"):
        refuse_request(user, path, fd, method=getattr(request, "method", None))


def after_auth():
    """ARCH-1 (as blind.after_auth): an API key / token request is authenticated after before_request; the same guard then."""
    if not getattr(frappe.local, "request", None) or not frappe.get_request_header("Authorization"):
        return
    if frappe.session.user in ("", "Guest"):
        return
    before_request()
