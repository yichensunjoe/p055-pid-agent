# Provider selection and persistent Agent runs

The Agent panel supports preset OpenAI-compatible Base URLs and custom endpoints (such as local Ollama, LM Studio, or remote OpenAI-compatible proxies). After entering a Base URL and optional API key, the web client can request the provider's `/models` endpoint to discover available models dynamically, or the user can manually enter any model identifier.

API keys remain in page memory only. They are sent with provider discovery, provider tests and generation requests, but are not persisted to the document database or browser storage. Diagnostics record only whether a key was present.

Automatic Agent execution remains mounted while the user switches between Properties, Layers/Systems, History and Agent tabs. The active request, retry trace, cancellation request and any high-risk approval remain available when the Agent tab is reopened.

Natural-language draw/edit generation shows the effective server timeout while it is preparing the preview and approval transaction. **停止生成** aborts the browser wait, advances the request generation and discards any late response; it is not presented as a server-side undo. Preparing cannot commit the drawing, and an unconfirmed result never becomes an approval to apply. Applying an approved transaction deliberately has no misleading “cancel means rolled back” button: if its response is interrupted, the client reads back the target revision and semantic-source digest instead of replaying approval or guessing success.

Connector route normalization removes local orthogonal doglegs whose transverse offset is no larger than one document grid interval. Larger intentional detours remain unchanged. Endpoint bindings, junction topology and flow-arrow properties are preserved.
