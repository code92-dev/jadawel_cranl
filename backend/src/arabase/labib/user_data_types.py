from jadawel.api.user.registries import UserDataType


class PasswordUserDataType(UserDataType):
    """Whether the user has a password, in the login and token-refresh responses. An
    account made through Labib has none until its owner sets one, so the settings
    don't ask for the old one."""

    type = "arabase_password"

    def get_user_data(self, user, request) -> dict:
        return {"is_set": user.has_usable_password()}
