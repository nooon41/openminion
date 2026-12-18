"""Official endpoints and protocol constants for ChatGPT plan access."""

ISSUER = "https://auth.openai.com"
AUTHORIZE_URL = f"{ISSUER}/api/accounts/authorize"
TOKEN_URL = f"{ISSUER}/api/accounts/oauth/token"
DISCOVERY_URL = f"{ISSUER}/.well-known/openid-configuration"
API_URL = "https://api.openai.com/v1"
USAGE_URL = "https://chatgpt.com/#settings/Usage"
SCOPES = "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"
REQUIRED_SCOPES = {"resource.invoke", "chatgpt.tokens.use.direct"}
DYNAMIC_CLIENT = "dynamic_agent_client"
TOOL_NAMESPACE = "openminion"
REFRESH_LEEWAY_SECONDS = 90
