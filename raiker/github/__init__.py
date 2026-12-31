"""GitHub connection: sign-in, credential methods and repository authority.

Connecting
grants nothing by itself: every credential reaches git or the API only through
:class:`raiker.runtime.git_credential.GitCredentialBroker`, under a grant.
"""
