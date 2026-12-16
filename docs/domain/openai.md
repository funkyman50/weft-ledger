# OpenAI domain notes

Observed Sign in with ChatGPT and OpenAI integration behavior that source code alone cannot explain. Product rules live in [system.md](../contract/system.md#ai-settings-and-openai-connection).

## Locally hosted Sign in with ChatGPT

- **Loopback callback constraint:** Authorization returns to `http://127.0.0.1:<port>/auth/callback` on the running local backend. A remote browser cannot deliver this loopback callback, so custom launches must set `WEFT_OPENAI_CALLBACK_PORT` to the port reachable by the local browser.
- **Single-use verification:** Require PKCE, `state`, `nonce`, and verified ID-token issuer, audience, signature, and expiry. Consume each pending authorization attempt once; the callback returns a minimal result page and never establishes a Weft application session.
- **Registration identity:** Email alone does not uniquely identify a registration across accounts or workspaces. Keep issued client IDs, verified identities, and credential sets separate per registration.

## Separate capability states and no silent fallback

- **Three distinct states:** Identity sign-in, granted ChatGPT plan-use permission, and verified model inference access are independent. Completing sign-in does not prove that a model is eligible or that inference succeeds.
- **Model catalog drift:** A previously selected model can disappear from a registration's eligible catalog. Preserve the unavailable selection visibly and require an explicit user choice; never fall back automatically to another model or an API key.
- **Synthetic check consumption:** Connection checks send a fixed synthetic prompt (never ledger data) and consume the selected ChatGPT plan's usage, so require explicit AI enablement and user acknowledgment before running them.

## Tokens, revocation, and error isolation

- **Rotating refresh tokens:** Serialize token refresh calls so concurrent requests do not race and invalidate each other's refresh token.
- **Uncertain remote revocation:** On Disconnect, clear local tokens while keeping registration identity for reconnect. If remote session revocation cannot be confirmed, disclose that and direct the user to disconnect the app in ChatGPT settings.
- **Session isolation:** Keep OpenAI auth and usage errors separate from Weft's own login session; a provider `401` must never log out the Weft browser session.
- **TLS:** HTTPX defaults to the `certifi` CA bundle unless `SSL_CERT_FILE` or `SSL_CERT_DIR` is explicitly set.
