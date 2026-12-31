from rest_framework.status import (
    HTTP_400_BAD_REQUEST,
    HTTP_403_FORBIDDEN,
    HTTP_409_CONFLICT,
)

ERROR_LABIB_PASS_INVALID = (
    "ERROR_LABIB_PASS_INVALID",
    HTTP_400_BAD_REQUEST,
    "This link from Labib ran out or was used already. Start again in Labib.",
)

ERROR_LABIB_ACCOUNT_UNAVAILABLE = (
    "ERROR_LABIB_ACCOUNT_UNAVAILABLE",
    HTTP_403_FORBIDDEN,
    "The Jadawel account for this person can't be used, or none can be made.",
)

ERROR_LABIB_NEEDS_CONSENT = (
    "ERROR_LABIB_NEEDS_CONSENT",
    HTTP_409_CONFLICT,
    "The person has to choose themselves what Labib may do.",
)
