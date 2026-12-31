class LabibPassInvalid(Exception):
    """The pass is not Labib's, ran out, was used, or is for something else."""


class LabibAccountUnavailable(Exception):
    """The Jadawel account can't be used, or none can be made."""


class LabibNeedsConsent(Exception):
    """The connection has something only the person can decide: they get the page
    where they choose what an app may do."""
