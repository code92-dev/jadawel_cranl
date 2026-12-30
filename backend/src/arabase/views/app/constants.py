"""Limits of an interactive page."""

READ = "read"
ADD = "add"
EDIT = "edit"
RIGHTS = (READ, ADD, EDIT)

MAX_TABLES = 20
MAX_FIELDS = 200
MAX_SCREENS = 30
MAX_TITLE_LENGTH = 100

DEFAULT_PAGE_SIZE = 50
MAX_PAGE_SIZE = 200
MAX_FILTERS = 20
MAX_SORTS = 3
MAX_SEARCH_LENGTH = 200
MAX_FILTER_VALUE_LENGTH = 1000

# Per person and page. A page that asks more often is told to wait.
READ_RATE = "300/m"
WRITE_RATE = "60/m"

# How long a save is remembered for a repeated request.
WRITE_MEMORY_HOURS = 24

# Never given to a page, whatever its manifest says: a password's hash, and a
# link that lets anybody who has it edit the row.
EXCLUDED_FIELD_TYPES = {"password", "form_view_edit_row"}

# Shown but not saved from a page.
READ_ONLY_FIELD_TYPES = {"file"}
