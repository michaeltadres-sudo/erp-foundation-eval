"""D-041 WP2: the registry of security-relevant doctypes (design C.2) as pure data. No logic here, no imports of Frappe.

REGISTRY maps the CANONICAL key of a doctype name (access_control.key: Unicode-compatibility folded, accents dropped, case folded, stripped, so that the spelling
a request uses does not matter) to a Rule. kind says how the security delta of a document is computed (access_control.delta):
  any       any insert, delete, rename, or a save that changes a field
  user      User: a new System User, a change of a field outside HARMLESS_USER_FIELDS, a password
  role      Role: create, rename, delete, or a change of ROLE_FIELDS
  children  a profile: create, rename, delete, or a change of its child table (rule.fields)
  fields    a change of rule.fields (or an insert / delete)
  settings  System Settings: a change of SYSTEM_SETTINGS_SECURITY_FIELDS
  docshare  a share of a sensitive doctype, or one that grants write / share / submit
  doctype   a new DocType or a change of its permission rows
  token     OAuth token / code for a user other than the session user (a Guest session, the OAuth endpoint, is not refused)
  import    Data Import of a doctype that is itself in the registry
`events` are the document events the rule listens on (Frappe's own names). `event` is the audit event written for an allowed change."""
from collections import namedtuple

Rule = namedtuple("Rule", "doctype rule_id kind event events fields")

SAVE = ("before_insert", "before_validate", "validate")
ALL = SAVE + ("on_trash", "before_rename")
NO_INSERT = ("before_validate", "validate", "on_trash", "before_rename")       # Deleted Document is made by Frappe on every delete: only its change / removal counts

ROLE_FIELDS = ("disabled", "desk_access", "two_factor_auth", "is_custom", "home_page")
POS_PROFILE_ACCESS_FIELDS = ("applicable_for_users", "warehouse", "company")

SYSTEM_SETTINGS_SECURITY_FIELDS = (
    # design A.3 row "System settings" (system_settings.json:289-569) and the login / session fields named by the plan
    "login_with_email_link", "login_with_email_link_expiry", "allow_login_using_mobile_number", "allow_login_using_user_name", "disable_user_pass_login",
    "two_factor_method", "bypass_2fa_for_retricted_ip_users", "bypass_restrict_ip_check_if_2fa_enabled", "enable_two_factor_auth", "lifespan_qrcode_image",
    "allow_guests_to_upload_files", "deny_multiple_sessions", "session_expiry", "session_expiry_mobile", "allow_consecutive_login_attempts",
    "allow_login_after_fail", "enable_password_policy", "minimum_password_score", "password_reset_limit", "logout_on_password_reset",
    "force_user_to_reset_password", "enable_prepared_report_user", "document_share_key_expiry", "strip_exif_metadata_from_uploaded_images",
    "enable_scheduler",         # review D RD-1: the scheduler runs the PARIS sealer, digest and expiry jobs (a change of it is enforced: access_control.enforced)
    "time_zone",                # review E RE-1: the site's clock (frappe now_datetime / nowdate); a change of it is enforced too (the PARIS deadlines use clock.py anyway)
    "enable_mcp",               # UPG-1664: MCP runs any whitelisted method the caller names (R13-1); the switch is the owner's
    "additional_mcp_roles",     # UPG-1664 (Frappe 16.68.0, MCP Access Role rows): the roles beyond Desk User that may use MCP; a table, compared row by row
)
# the System Settings fields whose change is the owner's in enforce (the others stay audit-only); UPG-1664: who may use MCP (the switch and the roles beyond Desk User)
ENFORCED_SYSTEM_SETTINGS = ("enable_scheduler", "time_zone", "enable_mcp", "additional_mcp_roles")

SENSITIVE_ROLES = ("System Manager", "PARIS IT", "PARIS Owner", "Accounts User", "Accounts Manager", "Auditor", "Script Manager", "Workspace Manager")
ADMIN_ROLES = ("System Manager", "PARIS IT", "Script Manager", "Workspace Manager", "Website Manager")
# design B.1: the technician role never carries these (refused at role assignment in WP4)
IT_FORBIDDEN_COMBINATION = ("Accounts User", "Accounts Manager")
SENSITIVE_SHARE_DOCTYPES = ("User", "Role", "Role Profile", "Module Profile", "Custom DocPerm", "Sales Invoice", "POS Invoice", "Payment Entry", "Journal Entry",
                            "POS Closing Entry", "POS Opening Entry", "Bank Account", "Account", "GL Entry")

_ACCESS = [
    ("User", "AC-USER", "user", "access_change", ALL, ()),
    ("Has Role", "AC-USER-ROLES", "any", "access_change", ("before_insert", "validate", "on_trash"), ()),
    ("User Role Profile", "AC-USER-ROLE-PROFILE", "any", "access_change", ("before_insert", "validate", "on_trash"), ()),
    ("Role", "AC-ROLE", "role", "access_change", ("before_insert", "before_validate", "on_trash", "before_rename"), ROLE_FIELDS),
    ("Role Profile", "AC-ROLE-PROFILE", "children", "access_change", ("before_insert", "validate", "on_trash", "before_rename"), ("roles",)),
    ("Module Profile", "AC-MODULE-PROFILE", "children", "access_change", ("before_insert", "validate", "on_trash", "before_rename"), ("block_modules",)),
    ("User Group", "AC-USER-GROUP", "any", "access_change", ("validate", "on_trash"), ()),
    ("User Permission", "AC-USER-PERMISSION", "any", "access_change", ("before_insert", "validate", "on_trash"), ()),
    ("Custom DocPerm", "AC-CUSTOM-DOCPERM", "any", "access_change", ("before_insert", "validate", "on_trash"), ()),
    ("DocType", "AC-DOCTYPE-PERMS", "doctype", "access_change", ("validate",), ("permissions",)),
    ("Custom Role", "AC-CUSTOM-ROLE", "any", "access_change", ("validate", "on_trash"), ()),
    ("Role Permission for Page and Report", "AC-ROLE-PERMISSION-PAGE", "any", "access_change", ("validate", "on_trash"), ()),
    ("User Type", "AC-USER-TYPE", "any", "access_change", ("validate", "on_trash"), ()),
    ("Permission Type", "AC-PERMISSION-TYPE", "any", "access_change", ("validate", "on_trash"), ()),
    ("DocShare", "AC-DOCSHARE", "docshare", "access_change", ("before_insert", "validate", "on_trash"), ()),
    ("Document Share Key", "AC-SHARE-KEY", "any", "access_change", ("before_insert",), ()),
    ("OAuth Bearer Token", "AC-OAUTH-TOKEN", "token", "access_change", ("before_insert", "validate", "on_trash"), ()),
    ("OAuth Authorization Code", "AC-OAUTH-CODE", "token", "access_change", ("before_insert", "validate", "on_trash"), ()),
    ("User Invitation", "AC-USER-INVITATION", "any", "access_change", ("before_insert", "validate"), ()),
    ("Domain Settings", "AC-DOMAIN-SETTINGS", "any", "access_change", ("before_validate",), ()),
    ("POS Profile", "AC-POS-PROFILE-ACCESS", "fields", "access_change", ("validate", "on_trash"), POS_PROFILE_ACCESS_FIELDS),
    ("Company", "AC-COMPANY", "any", "access_change", ("validate", "on_trash"), ()),
    ("Data Import", "AC-DATA-IMPORT", "import", "access_change", ("validate",), ()),
    # D-057 RA-14: an exceptional cross-branch cash authority is a grant of rights: the designated owner's alone (with his code, and his device once he has one)
    ("PARIS Branch Authority", "AC-BRANCH-AUTHORITY", "any", "access_change", ALL, ()),
    # D-062 (NEW-A2-1): a figures grant opens a branch's sales figures: the owner's alone through the same proof path (code, passkey once bound, job proof)
    ("PARIS Figures Grant", "AC-FIGURES-GRANT", "any", "access_change", ALL, ()),
    # review D RD-1 (D-064): the scheduler's evidence and its queue are the owner's (a log is written by the scheduler itself: its insert is not a change)
    ("Scheduled Job Log", "AC-SCHEDULED-JOB-LOG", "any", "customisation_change", ("validate", "on_trash", "before_rename"), ()),
    ("RQ Job", "AC-RQ-JOB", "any", "customisation_change", ("on_trash",), ()),
    # D-075: which branch a stock keeper works in is the owner's decision alone
    ("PARIS Stock Keeper", "AC-STOCK-KEEPER", "any", "access_change", ALL, ()),
    # D-075 part 2: chain-wide stock is granted and revoked per person by the designated owner alone (code, passkey once bound)
    ("PARIS Stock Chain Grant", "AC-STOCK-CHAIN-GRANT", "any", "access_change", ALL, ()),
    # D-066: the emergency approver (Beshoy) is designated and removed by the owner alone
    ("PARIS Emergency Approver", "AC-EMERGENCY-APPROVER", "any", "access_change", ALL, ()),
]
_SETTINGS = [
    ("System Settings", "AC-SYSTEM-SETTINGS", "settings", "security_setting_change", ("validate",), SYSTEM_SETTINGS_SECURITY_FIELDS),
] + [(dt, rid, "any", "security_setting_change", ("validate", "on_trash"), ()) for dt, rid in (
    ("Email Account", "AC-EMAIL-ACCOUNT"), ("Email Domain", "AC-EMAIL-DOMAIN"), ("OAuth Client", "AC-OAUTH-CLIENT"), ("OAuth Provider Settings", "AC-OAUTH-PROVIDER"),
    ("Social Login Key", "AC-SOCIAL-LOGIN"), ("LDAP Settings", "AC-LDAP"), ("Connected App", "AC-CONNECTED-APP"), ("SMS Settings", "AC-SMS-SETTINGS"),
    ("Push Notification Settings", "AC-PUSH-SETTINGS"))]
_CUSTOMISATION = [(dt, "AC-CUSTOM-" + dt.upper().replace(" ", "-"), "any", "customisation_change",
                   NO_INSERT if dt in ("Deleted Document",) else (("before_insert", "validate", "on_trash", "before_rename") if dt in ("Client Script", "Server Script")
                                                                  else ("before_insert", "validate", "on_trash")), ()) for dt in (
    "Server Script", "Client Script", "Custom Field", "Property Setter", "Print Format", "Letter Head", "Notification", "Webhook", "Email Template",
    "Address Template", "Terms and Conditions", "Report", "Auto Email Report", "Scheduled Job Type", "Workflow", "Workspace", "Custom HTML Block", "Web Page",
    "Web Form", "Website Settings", "Website Script", "Website Theme", "Translation", "Log Settings", "Package Import", "Module Def", "Deleted Document",
    "Transaction Deletion Record", "Flow Tool", "Flow Agent", "Flow Skill", "Flow Trigger",
    # D-057 NF-3: the other doctypes whose documents carry code or HTML run in the desk / website origin (census of the installed meta, tests/paris/d041_suite_repairA2.py)
    "Dashboard Chart", "Number Card", "Dashboard", "DocType Layout", "Web Template", "Form Tour", "Navbar Settings", "Studio Page", "Studio Component",
    "Print Format Field Template", "Print Style", "Website Slideshow", "Print Format Snippet", "Support Settings",
    # review C RC-1: text the desk inserts as HTML (translations, onboarding markdown, studio app files)
    "Onboarding Step", "Studio App File",
    # D-062 (NEW-A2-2): who configures an automation (its identity is checked separately, automation_guard)
    "Automation Flow",
    # UPG-1664 (Frappe 16.68.0): Custom Icon SVG goes into the sprite of every desk page; Flow Provider / Flow Model decide which AI service the site's chat data goes to
    "Custom Icon", "Flow Provider", "Flow Model")]

REGISTRY_ROWS = _ACCESS + _SETTINGS + _CUSTOMISATION
TEMPLATE_DOCTYPES = ("Print Format", "Letter Head", "Email Template", "Address Template", "Terms and Conditions", "Notification", "Web Page", "Web Form")
CODE_DOCTYPES = ("Server Script", "Client Script", "Webhook", "Website Script", "Custom HTML Block", "Scheduled Job Type")
# derived system flows (design C.5): {flow: doctypes it may write}
DERIVED_FLOWS = {"branch_sync": ("User Permission",), "role_profile_cascade": ("User",), "recovery": ("User",),
                 "rename_grant_drop": ("PARIS Figures Grant",),      # D-064: the grant of a user id the owner renames is dropped (removal only; access_control.decide)
                 "integrity_restore": ("Property Setter", "Scheduled Job Type")}     # review D RD-1 / RD-2: paris_erp.integrity puts PARIS's own protections back
DERIVED_FLOW_OPS = {"rename_grant_drop": ("delete",), "integrity_restore": ("insert", "update")}     # a flow listed here may make only these operations
# a doctype saved by Frappe itself during normal work is listed here with the reason, so that a reviewer sees what the WP2 audit mode would have to except
KNOWN_SYSTEM_WRITERS = {"Deleted Document": "made by Frappe on every delete: insert is not a delta"}

# D-057 NF-3 / RA-6: documents that carry code or HTML executed in the browser of whoever opens them (desk or website: the same origin as the owner's desk and his device
# key), or templates rendered as the user who triggers them. Creating, changing, renaming or deleting one is the designated owner's alone (with his code and device), whoever
# else asks (Administrator and every System Manager included). The value names a condition: None = always; otherwise the document carries code only when the condition holds
# (a chart / card / workspace without custom code stays an ordinary document). Client Script and Server Script keep their own rules (RA-6, D-051).
CODE_BEARING = {
    "Report": None, "Web Form": None, "Custom HTML Block": None, "Web Page": None, "Print Format": None, "Print Format Field Template": None, "Print Style": None,
    "Letter Head": None, "Notification": None, "DocType Layout": None, "Website Script": None, "Website Theme": None, "Website Settings": None, "Web Template": None,
    "Form Tour": None, "Navbar Settings": None, "Studio Page": None, "Studio Component": None, "Flow Tool": None, "Website Slideshow": None, "Dashboard": "dashboard_has_code",
    "Workspace": "workspace_has_code", "Dashboard Chart": "chart_has_code", "Number Card": "card_has_code",
    "Print Format Snippet": None, "Support Settings": None,          # found by the CI census: print snippets, the support portal's HTML sections
    # review C RC-1: a Translation's text is inserted as HTML in every desk page (Frappe does not sanitise its Code field; its own sanitize_html returns any valid JSON
    # unchanged); Onboarding Step markdown and Studio App File content are rendered in the desk; Flow Agent / Flow Skill instructions drive an agent as the user
    "Translation": None, "Onboarding Step": None, "Studio App File": None, "Flow Agent": None, "Flow Skill": None,
    # D-062 (NEW-A2-2): an automation runs work in the background under an identity: the owner's alone to configure
    "Automation Flow": None, "Flow Trigger": None,
    "Custom Icon": None, "Flow Provider": None, "Flow Model": None,   # UPG-1664 review: which AI service gets the site's chat data (an older gap) is the owner's too             # UPG-1664 (Frappe 16.68.0): an SVG put into the icon sprite of every desk page (the owner's browser), sanitized upstream; the owner's alone
    # WP6E (Michael's decision of 18 Dec 2026, review 11 T01): a server template with Jinja runs as whoever renders it (frappe.render_template over the
    # stored text): the owner's alone to write, change or delete. A template with plain text stays an ordinary document (template_guard_logic.JINJA_FIELDS)
    "Email Template": "template_has_jinja", "Address Template": "template_has_jinja", "Terms and Conditions": "template_has_jinja",
}
# Doctypes with Code / HTML Editor / unfiltered fields that do NOT run them in a browser: logs and stored data (shown escaped or never), and server-side expression layers that
# are recorded for WP6 / OD-A2-4 (D-057 (8): not closed in this round). The census fails on any doctype in none of the lists.
CODE_INERT = (
    "Access Log", "Communication", "Comment", "Console Log", "Data Import", "Data Import Log", "Deleted Document", "Email Queue", "Error Log", "Integration Request",
    "Notification Log", "Package Import", "Patch Log", "Permission Inspector", "Personal Data Deletion Request", "Prepared Report", "RQ Job", "Recorder", "SMS Log",
    "Scheduled Job Log", "System Console", "System Health Report", "Unhandled Email", "Version", "Web Form Request", "Webhook Request Log", "Flow Run", "File",
    "Email Account", "Kanban Board", "List View Settings", "Dashboard Settings", "Desktop Layout", "User", "Social Login Key",
    # found by the CI census of Frappe 16.60.2 / ERPNext 16.60.0: stored data (JSON, tax maps, lists), logs and desk sidebar configuration (JSON filters, no code)
    "Automation Run", "Flow Session", "Purchase Receipt", "Quotation", "Sales Order", "Supplier Quotation", "Purchase Order", "Purchase Invoice", "Common Code",
    "Repost Accounting Ledger", "Company", "Repost Item Valuation", "Bank Statement Import", "Shareholder", "Task", "SMS Center", "Request for Quotation",
    "Sidebar", "Custom Sidebar", "Workspace Sidebar",
)
CODE_WP6 = ("Assignment Rule", "Webhook", "Workflow",
            # server-side formulas / conditions evaluated by safe_eval (the X01 class, WP6): recorded, not closed in this round
            "Financial Report Template", "Inventory Dimension", "Service Level Agreement", "Quality Inspection Template", "Quality Inspection", "Supplier Scorecard Period",
            "Supplier Scorecard", "Supplier Scorecard Criteria", "Pricing Rule")        # server templates / expressions (T01 / X01 class)
CODE_OD_A2_4 = ("Custom Field", "Property Setter", "Customize Form")                                                              # desk eval: expressions (OD-A2-4)


def code_inert_list():
    """Bench / CI (review C RC-1): the doctypes classified as inert, for the browser re-audit of tests/paris/d041_suite_repairA2.py (A2_X03)."""
    return list(CODE_INERT)
