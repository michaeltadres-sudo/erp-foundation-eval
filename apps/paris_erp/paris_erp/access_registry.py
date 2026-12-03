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
)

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
    "Transaction Deletion Record", "Flow Tool", "Flow Agent", "Flow Skill", "Flow Trigger")]

REGISTRY_ROWS = _ACCESS + _SETTINGS + _CUSTOMISATION
TEMPLATE_DOCTYPES = ("Print Format", "Letter Head", "Email Template", "Address Template", "Terms and Conditions", "Notification", "Web Page", "Web Form")
CODE_DOCTYPES = ("Server Script", "Client Script", "Webhook", "Website Script", "Custom HTML Block", "Scheduled Job Type")
# derived system flows (design C.5): {flow: doctypes it may write}
DERIVED_FLOWS = {"branch_sync": ("User Permission",), "role_profile_cascade": ("User",), "recovery": ("User",)}
# a doctype saved by Frappe itself during normal work is listed here with the reason, so that a reviewer sees what the WP2 audit mode would have to except
KNOWN_SYSTEM_WRITERS = {"Deleted Document": "made by Frappe on every delete: insert is not a delta"}
