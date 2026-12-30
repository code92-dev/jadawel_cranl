def get_api_kwargs(token):
    return {
        "format": "json",
        "HTTP_AUTHORIZATION": f"JWT {token}",
        "HTTP_CLIENTSESSIONID": "test",
    }


# What every node has when nothing was chosen for when it fails.
DEFAULT_ERROR_POLICY = {
    "on_failure": "stop",
    "max_retries": 2,
    "retry_condition": {"formula": "", "mode": "simple", "version": "0.1"},
}
