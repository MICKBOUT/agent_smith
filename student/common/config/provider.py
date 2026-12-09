class Provider:
    API_KEY_NAME = "API_KEY"
    NAME = "UserProvider"

    def __init__(self, provider_url: str, model_name: str):
        self.URL = provider_url
        self.MODEL_NAME = model_name
