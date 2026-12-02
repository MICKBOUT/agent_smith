from abc import ABC


class Provider(ABC):
    API_KEY_NAME = "API_KEY"
    URL = ""
    MODEL_NAME = ""
    NAME = "UserProvider"


class UserProvider(Provider):
    def __init__(self, provider_url: str, model_name: str):
        self.URL = provider_url
        self.MODEL_NAME = model_name
