# Google Gen AI SDK

[![PyPI version](https://img.shields.io/pypi/v/google-genai.svg)](https://pypi.org/project/google-genai/)
![Python support](https://img.shields.io/pypi/pyversions/google-genai)
[![PyPI - Downloads](https://img.shields.io/pypi/dw/google-genai)](https://pypistats.org/packages/google-genai)

--------
**Documentation:** https://googleapis.github.io/python-genai/
-----

Google Gen AI Python SDK provides an interface for developers to integrate
Google's generative models into their Python applications. It supports
the [Gemini Developer API](https://aistudio.google.com/docs) and
[Gemini platform](https://docs.cloud.google.com/gemini-enterprise-agent-platform)
APIs.

> [!TIP]
>
> **Use the Interactions API for new code.** `client.interactions.create()` is
> the standard interface for Gemini models and agents. It covers text,
> streaming, multi-turn state, tools, structured output, thinking, and
> multimodal input and output. `client.models.generate_content()` is the legacy
> API and remains fully supported for existing code. Start with the
> [Quickstart](#quickstart-interactions-api) below.

> [!WARNING]
>
> Major version 3 changes:
>
> * **Default Gemini Developer API version is now `v1` (was `v1beta`).**
>   Gemini platform (formerly Vertex AI) clients are unaffected and still default to
>   `v1beta1`.
>     * The `gemini-flash-latest`, `gemini-flash-lite-latest` and
>       `gemini-pro-latest` aliases exist only on `v1beta`. Use a specific
>       model version, or switch back to `v1beta`.
>     * To restore the previous default, set `GOOGLE_GENAI_API_VERSION=beta`
>       (or an explicit version such as `v1beta`), or pass
>       `types.HttpOptions(api_version='v1beta')`, which takes precedence.
> * **Default HTTP client is now `httpx2` (was `httpx`), and `httpx` is no
>   longer installed by default.**
>     * To restore `httpx` as the default, do both: install
>       `google-genai[httpx]` and set `GOOGLE_GENAI_HTTP_CLIENT=httpx`.
>       Alternatively, pass `httpx_client` / `httpx_async_client` in
>       `HttpOptions`.
>     * To migrate to `httpx2`, `import httpx2 as httpx` is sufficient in most
>       cases.
>     * `httpx2` verifies SSL certificates against the OS trust store instead
>       of `certifi` when `SSL_CERT_FILE` and `SSL_CERT_DIR` are not set.
>     * Objects passed in `HttpOptions(client_args=..., async_client_args=...)`
>       (such as `Timeout`, `Limits`, transports, `Auth` subclasses) and
>       transport exceptions you catch (`TimeoutException`, `ConnectError`,
>       `HTTPError`) must come from the active HTTP client package.
> * **interactions:** `CodeExecutionResultStep.result` changes from `string`
>   to the `CodeExecutionResultStepResult` union. Check which variant is
>   present and read the string from it. The JSON for text-only results is
>   unchanged.
>
> To avoid unexpected updates, pin the SDK version to `< 3.0.0`.

## Agent Skills

Large Language Models (LLMs) and generative AI coding assistants are often trained on static datasets. As a result, they may be unaware of recent updates and suggest outdated or legacy libraries.

To ensure your AI coding helper (such as Antigravity, Claude Code, Cursor, or other IDE extensions) generates up-to-date code using the correct SDK syntax and best practices, we recommend equipping your assistant with **Gemini API Skills**. Loading these skills injects the correct patterns and guidelines directly into your AI assistant's context.

Depending on your target platform, use the corresponding Agent Skill repository:

*   **Gemini Developer API**: Use the [google-gemini/gemini-skills](https://github.com/google-gemini/gemini-skills) repository.
*   **Gemini platform (formerly Vertex AI)**: Use the [google/skills](https://github.com/google/skills/tree/main/skills/cloud/gemini-api) repository.

## Installation

```sh
pip install google-genai
```

<small>With `uv`:</small>

```sh
uv pip install google-genai
```

## Migrate from google-generativeai

A codemod tool automates migration from the legacy `google-generativeai` SDK to `google-genai`. Install with the migrate extra and run on your codebase:

```sh
pip install google-genai[migrate]
```

```sh
# Preview changes (unified diff)
genai-migrate ./my_app/ --diff

# Apply changes in-place
genai-migrate ./my_app/ --in-place
```

**Before (legacy):**
```python
import google.generativeai as genai
genai.configure(api_key="YOUR_API_KEY")
model = genai.GenerativeModel("gemini-1.5-flash")
response = model.generate_content("Hello")
```

**After (migrated):**
```python
from google import genai
client = genai.Client(api_key="YOUR_API_KEY")
model = genai.GenerativeModel("gemini-1.5-flash")
response = client.models.generate_content(model="gemini-1.5-flash", contents="Hello")
```

**Supported transforms:**

| Legacy pattern | New pattern |
|---|---|
| `import google.generativeai as genai` | `from google import genai` |
| `genai.configure(api_key=...)` | `client = genai.Client(api_key=...)` |
| `genai.GenerativeModel(...)` | `client.models.generate_content(model=..., ...)` |
| `model.generate_content(...)` | `client.models.generate_content(model=..., contents=...)` |
| `model.start_chat(...)` | `client.chats.create(model=..., config=...)` |
| `model.count_tokens(...)` | `client.models.count_tokens(model=..., contents=...)` |

**Known limitations:** `generation_config`/`safety_settings` folding into `config=` is not yet automated; `history=` in `start_chat` is stubbed.

## Imports

```python
from google import genai
from google.genai import types
```

## Create a client

Please run one of the following code blocks to create a client for
different services ([Gemini Developer API](https://aistudio.google.com/docs) or [Gemini platform](https://docs.cloud.google.com/gemini-enterprise-agent-platform)).

```python
from google import genai

# Only run this block for Gemini Developer API
client = genai.Client(api_key='GEMINI_API_KEY')
```

```python
from google import genai

# Only run this block for Gemini platform
client = genai.Client(
    enterprise=True, project='your-project-id', location='global'
)
```

## Quickstart (Interactions API)

The examples in this section use the Gemini Developer API (AI Studio).
`genai.Client()` reads your API key from `GEMINI_API_KEY`.

For Gemini platform (formerly Vertex AI), set the environment variables
described in "(Optional) Using environment variables" under
[Using types](#using-types) instead, or pass a client from
[Create a client](#create-a-client).

### Generate text

```python
from google import genai

client = genai.Client()

interaction = client.interactions.create(
    model='gemini-4-hydrogen',
    input='Why is the sky blue?',
)
print(interaction.output_text)
```

### System instructions and generation config

```python
from google import genai

client = genai.Client()

interaction = client.interactions.create(
    model='gemini-4-hydrogen',
    system_instruction='You are a pirate. Answer in one sentence.',
    input='What is the capital of France?',
    generation_config={
        'temperature': 0.7,
        'max_output_tokens': 1024,
        'thinking_level': 'low',
    },
)
print(interaction.output_text)
```

### Stream the response

```python
from google import genai

client = genai.Client()

stream = client.interactions.create(
    model='gemini-4-hydrogen',
    input='Write a four-line poem about the ocean.',
    stream=True,
)
for event in stream:
    if event.event_type == 'step.delta' and event.delta.type == 'text':
        print(event.delta.text, end='', flush=True)
print()
```

### Multi-turn conversation

You can keep the conversation history yourself (client-side) or let the server
keep it (server-side).

**Client-side history.** Keep a list of steps, append the model's response
steps after each turn, add the next `user_input` step, and send the whole list
as `input`. With `store=False`, nothing is stored on the server. If the model
thinks or calls tools, resend all returned steps unchanged.

```python
from google import genai

client = genai.Client()

history = [
    {'type': 'user_input', 'content': [{'type': 'text', 'text': 'Hi, my name is Amir.'}]},
]
first = client.interactions.create(
    model='gemini-4-hydrogen',
    input=history,
    store=False,
)
print(first.output_text)

history.extend(step.model_dump() for step in first.steps)
history.append(
    {'type': 'user_input', 'content': [{'type': 'text', 'text': 'What is my name?'}]}
)
second = client.interactions.create(
    model='gemini-4-hydrogen',
    input=history,
    store=False,
)
print(second.output_text)
```

**Server-side history.** Pass `previous_interaction_id` to continue from an
earlier turn without resending the history. Re-send `tools`,
`system_instruction`, and `generation_config` on each turn if you need them.

```python
from google import genai

client = genai.Client()

first = client.interactions.create(
    model='gemini-4-hydrogen',
    input='Hi, my name is Amir.',
)
second = client.interactions.create(
    model='gemini-4-hydrogen',
    input='What is my name?',
    previous_interaction_id=first.id,
)
print(second.output_text)
```

### Structured output

```python
from google import genai
from pydantic import BaseModel


class Recipe(BaseModel):
    recipe_name: str
    ingredients: list[str]


client = genai.Client()

interaction = client.interactions.create(
    model='gemini-4-hydrogen',
    input='Give me a simple cookie recipe.',
    response_format={
        'type': 'text',
        'mime_type': 'application/json',
        'schema': Recipe.model_json_schema(),
    },
)
recipe = Recipe.model_validate_json(interaction.output_text)
print(recipe.recipe_name, recipe.ingredients)
```

### Function calling

```python
from google import genai

client = genai.Client()


def get_weather(city: str) -> str:
    return f'It is sunny and 22°C in {city}.'


weather_tool = {
    'type': 'function',
    'name': 'get_weather',
    'description': 'Gets the current weather for a city.',
    'parameters': {
        'type': 'object',
        'properties': {'city': {'type': 'string'}},
        'required': ['city'],
    },
}

interaction = client.interactions.create(
    model='gemini-4-hydrogen',
    input='What is the weather in Paris and in Tokyo?',
    tools=[weather_tool],
)

# The model can request several calls at once; answer all of them together.
function_results = [
    {
        'type': 'function_result',
        'name': step.name,
        'call_id': step.id,
        'result': get_weather(**step.arguments),
    }
    for step in interaction.steps
    if step.type == 'function_call'
]
if function_results:
    interaction = client.interactions.create(
        model='gemini-4-hydrogen',
        previous_interaction_id=interaction.id,
        tools=[weather_tool],
        input=function_results,
    )
print(interaction.output_text)
```

### Thinking

```python
from google import genai

client = genai.Client()

interaction = client.interactions.create(
    model='gemini-4-hydrogen',
    input='What is the sum of the first 10 prime numbers?',
    generation_config={
        'thinking_level': 'high',
        'thinking_summaries': 'auto',
    },
)

for step in interaction.steps:
    if step.type == 'thought':
        for block in step.summary or []:
            if block.type == 'text':
                print('Thought summary:', block.text)
print('Answer:', interaction.output_text)
```

### Image input

```python
import base64

from google import genai

client = genai.Client()

with open('image.png', 'rb') as f:
    image_data = base64.b64encode(f.read()).decode('utf-8')

interaction = client.interactions.create(
    model='gemini-4-hydrogen',
    input=[
        {'type': 'text', 'text': 'Describe this image.'},
        {'type': 'image', 'data': image_data, 'mime_type': 'image/png'},
    ],
)
print(interaction.output_text)
```

### PDF, audio, and video input

Upload the file with the Files API (Gemini Developer API only), then pass its
URI. Use `'document'` for PDFs, `'audio'` for audio, and `'video'` for video.

```python
from google import genai

client = genai.Client()

pdf = client.files.upload(file='document.pdf')
audio = client.files.upload(file='audio.mp3')

interaction = client.interactions.create(
    model='gemini-4-hydrogen',
    input=[
        {'type': 'text', 'text': 'Summarize the PDF, then list action items from the audio.'},
        {'type': 'document', 'uri': pdf.uri, 'mime_type': pdf.mime_type},
        {'type': 'audio', 'uri': audio.uri, 'mime_type': audio.mime_type},
    ],
)
print(interaction.output_text)
```

### Safety settings

```python
from google import genai

client = genai.Client()

interaction = client.interactions.create(
    model='gemini-4-hydrogen',
    input='Tell me a story about a dragon.',
    safety_settings=[
        {'type': 'hate_speech', 'threshold': 'block_low_and_above'},
        {'type': 'dangerous_content', 'threshold': 'block_medium_and_above'},
    ],
)
print(interaction.output_text)
```

### Context caching

Requests that repeat the same long prefix (system instruction, tools, and the
start of `input`) reuse it through implicit caching. Keep the shared part first
and identical across calls, then check `usage.total_cached_tokens`. Implicit
caching is best effort, so the first call (and sometimes later ones) reports 0.

```python
from google import genai

client = genai.Client()

manual = '\n'.join(
    f'Policy {i}: Standard response time is 4 hours for tier {i % 3 + 1}.'
    for i in range(1, 801)
)
system_instruction = 'Answer questions using only the policy manual.'

for question in ['What is policy 7?', 'What is policy 42?']:
    interaction = client.interactions.create(
        model='gemini-4-hydrogen',
        system_instruction=system_instruction,
        input=f'{manual}\n\nQuestion: {question}',
    )
    print(interaction.output_text)
    print('Cached tokens:', interaction.usage.total_cached_tokens or 0)
```

### Background mode

```python
import time

from google import genai

client = genai.Client()

interaction = client.interactions.create(
    model='gemini-4-hydrogen',
    input='Write a short guide to space exploration.',
    background=True,
)
while interaction.status in ('queued', 'in_progress'):
    time.sleep(5)
    interaction = client.interactions.get(id=interaction.id)
print(interaction.status)
print(interaction.output_text)
```

## Using types

All API methods support Pydantic types and dictionaries, which you can access
from `google.genai.types`. You can import the types module with the following:

```python
from google.genai import types
```

Below is an example `generate_content()` call using `Part` from the `types` module:

```python
response = client.models.generate_content(
    model='gemini-4-hydrogen',
    contents=types.Part.from_text(text='Why is the sky blue?')
)
```

Alternatively, you can accomplish the same request using dictionaries instead of
types:

```python
response = client.models.generate_content(
    model='gemini-4-hydrogen',
    contents={'text': 'Why is the sky blue?'}
)
```

**(Optional) Using environment variables:**

You can create a client by configuring the necessary environment variables.
Configuration setup instructions depends on whether you're using the Gemini
Developer API or the Gemini API in Gemini platform.

**Gemini Developer API:** Set the `GEMINI_API_KEY` or `GOOGLE_API_KEY`.
It will automatically be picked up by the client. It's recommended that you
set only one of those variables, but if both are set, `GOOGLE_API_KEY` takes
precedence.

```bash
export GEMINI_API_KEY='your-api-key'
```

**Gemini API in Gemini platform:** Set `GOOGLE_GENAI_USE_ENTERPRISE`,
`GOOGLE_CLOUD_PROJECT` and `GOOGLE_CLOUD_LOCATION`, as shown below:

```bash
export GOOGLE_GENAI_USE_ENTERPRISE=true
export GOOGLE_CLOUD_PROJECT='your-project-id'
export GOOGLE_CLOUD_LOCATION='global'
```

```python
from google import genai

client = genai.Client()
```

## Close a client

Explicitly close the sync client to ensure that resources, such as the
underlying HTTP connections, are properly cleaned up and closed.

```python
from google.genai import Client

client = Client()
response_1 = client.models.generate_content(
    model=MODEL_ID,
    contents='Hello',
)
response_2 = client.models.generate_content(
    model=MODEL_ID,
    contents='Ask a question',
)
# Close the sync client to release resources.
client.close()
```

To explicitly close the async client:

```python
from google.genai import Client

aclient = Client(
    enterprise=True, project='my-project-id', location='global'
).aio
response_1 = await aclient.models.generate_content(
    model=MODEL_ID,
    contents='Hello',
)
response_2 = await aclient.models.generate_content(
    model=MODEL_ID,
    contents='Ask a question',
)
# Close the async client to release resources.
await aclient.aclose()
```

## Client context managers

By using the sync client context manager, it will close the underlying
sync client when exiting the with block and avoid httpx "client has been closed" error like [issues#1763](https://github.com/googleapis/python-genai/issues/1763).

```python
from google.genai import Client

with Client() as client:
    response_1 = client.models.generate_content(
        model=MODEL_ID,
        contents='Hello',
    )
    response_2 = client.models.generate_content(
        model=MODEL_ID,
        contents='Ask a question',
    )
```

By using the async client context manager, it will close the underlying
 async client when exiting the with block.

```python
from google.genai import Client

async with Client().aio as aclient:
    response_1 = await aclient.models.generate_content(
        model=MODEL_ID,
        contents='Hello',
    )
    response_2 = await aclient.models.generate_content(
        model=MODEL_ID,
        contents='Ask a question',
    )
```

### API Selection

By default, the SDK uses:
- the stable `v1` API endpoints for the Gemini Developer API.
- and the beta `v1beta1` API endpoints for Gemini platform.

A different API version (for example `v1beta` or `v1alpha`) can be selected
with `http_options` or with the `GOOGLE_GENAI_API_VERSION` environment
variable. An explicitly configured version in `http_options` takes precedence
over the environment variable. Setting `GOOGLE_GENAI_API_VERSION=beta` selects
the beta version of whichever backend is in use: `v1beta` for the Gemini
Developer API and `v1beta1` for Gemini platform.

To set the API version use `http_options`. For example, to set the API version
to `v1` for Gemini platform:

```python
from google import genai
from google.genai import types

client = genai.Client(
    enterprise=True,
    project='your-project-id',
    location='global',
    http_options=types.HttpOptions(api_version='v1')
)
```

To set the API version to `v1alpha` for the Gemini Developer API:

```python
from google import genai
from google.genai import types

client = genai.Client(
    api_key='GEMINI_API_KEY',
    http_options=types.HttpOptions(api_version='v1alpha')
)
```

### HTTP client option: httpx

By default, the SDK uses [`httpx2`](https://github.com/pydantic/httpx2) for its HTTP transport. You can opt in to
legacy `httpx` by installing `google-genai[httpx]`
and setting the `GOOGLE_GENAI_HTTP_CLIENT` environment variable:

```bash
export GOOGLE_GENAI_HTTP_CLIENT=httpx
```

Alternatively, you can directly inject an `httpx.Client` or `httpx.AsyncClient`
via `HttpOptions`:

```python
import httpx
from google import genai
from google.genai import types

client = genai.Client(
    http_options=types.HttpOptions(
        httpx_client=httpx.Client(),
        httpx_async_client=httpx.AsyncClient(),
    )
)
```

### Faster async client option: Aiohttp

By default we use httpx2 for both sync and async client implementations. In order
to have faster performance, you may install `google-genai[aiohttp]`. In Gen AI
SDK we configure `trust_env=True` to match with the default behavior of httpx2.
Additional args of `aiohttp.ClientSession.request()` ([see `_RequestOptions` args](https://github.com/aio-libs/aiohttp/blob/v3.12.13/aiohttp/client.py#L170)) can be passed
through the following way:

```python
http_options = types.HttpOptions(
    async_client_args={'cookies': ..., 'ssl': ...},
)

client=Client(..., http_options=http_options)
```


### Proxy

Both httpx2 and aiohttp libraries use `urllib.request.getproxies` from
environment variables. Before client initialization, you may set proxy (and
optional `SSL_CERT_FILE`) by setting the environment variables:

```bash
export HTTPS_PROXY='http://username:password@proxy_uri:port'
export SSL_CERT_FILE='client.pem'
```

If you need `socks5` proxy, httpx2 [supports](https://www.python-httpx.org/advanced/proxies/#socks) `socks5` proxy if you pass it via
args to `httpx2.Client()`. You may install `httpx2[socks]` to use it.
Then, you can pass it through the following way:

```python
http_options = types.HttpOptions(
    client_args={'proxy': 'socks5://user:pass@host:port'},
    async_client_args={'proxy': 'socks5://user:pass@host:port'},
)

client=Client(..., http_options=http_options)
```

### Custom base url

In some cases you might need a custom base url (for example, API gateway proxy
server) and bypass some authentication checks for project, location, or API key.
You may pass the custom base url like this:

```python
client = Client(
    enterprise=True,
    http_options=types.HttpOptionsDict(
        base_url='https://test-api-gateway-proxy.com',
        base_url_resource_scope=types.ResourceScope.COLLECTION,
    ),
)

response = client.models.generate_content(
    model='gemini-4-hydrogen', contents='Why is the sky blue?'
)
```

If `base_url_resource_scope=types.ResourceScope.COLLECTION`, the resource name
will not include api version, project, or location.

Expected request url will be:
https://test-api-gateway-proxy.com/publishers/google/models/gemini-4-hydrogen

## Types

Parameter types can be specified as either dictionaries(`TypedDict`) or
[Pydantic Models](https://docs.pydantic.dev/latest/concepts/models/).
Pydantic model types are available in the `types` module.

## Models

The `client.models` module exposes model inferencing and model getters.
See the 'Create a client' section above to initialize a client.

### Generate Content

> [!NOTE]
> `generate_content` is the legacy API. For new code, use
> `client.interactions.create()`; see the
> [Quickstart](#quickstart-interactions-api) for the common patterns.

#### with text content input (text output)

```python
response = client.models.generate_content(
    model='gemini-4-hydrogen', contents='Why is the sky blue?'
)
print(response.text)
```

#### with text content input (image output)

```python
from google.genai import types

response = client.models.generate_content(
    model='gemini-nano-banana-2.1',
    contents='A cartoon infographic for flying sneakers',
    config=types.GenerateContentConfig(
        response_modalities=["IMAGE"],
        image_config=types.ImageConfig(
            aspect_ratio="9:16",
        ),
    ),
)

for part in response.parts:
    if part.inline_data:
        generated_image = part.as_image()
        generated_image.show()
```

#### with text content input (audio / speech output)

```python
from google.genai import types

response = client.models.generate_content(
    model='gemini-3.8-flash-tts',
    contents='Give me a cheerful greeting.',
    config=types.GenerateContentConfig(
        response_modalities=['AUDIO'],
        speech_config=types.SpeechConfig(
            voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(
                    voice_name='Aoede'
                )
            )
        ),
    ),
)

for part in response.parts:
    if part.inline_data:
        with open('greeting.wav', 'wb') as f:
            f.write(part.inline_data.data)
```

#### with uploaded file (Gemini Developer API only)

Download the file in console.

```sh
!wget -q https://storage.googleapis.com/generativeai-downloads/data/a11.txt
```

python code.

```python
file = client.files.upload(file='a11.txt')
response = client.models.generate_content(
    model='gemini-4-hydrogen',
    contents=['Could you summarize this file?', file]
)
print(response.text)
```

#### How to structure `contents` argument for `generate_content`

The SDK always converts the inputs to the `contents` argument into
`list[types.Content]`.
The following shows some common ways to provide your inputs.

##### Provide a `list[types.Content]`

This is the canonical way to provide contents, SDK will not do any conversion.

##### Provide a `types.Content` instance

```python
from google.genai import types

contents = types.Content(
    role='user',
    parts=[types.Part.from_text(text='Why is the sky blue?')]
)
```

SDK converts this to

```python
[
    types.Content(
        role='user',
        parts=[types.Part.from_text(text='Why is the sky blue?')]
    )
]
```

##### Provide a string

```python
contents='Why is the sky blue?'
```

The SDK will assume this is a text part, and it converts this into the following:

```python
[
    types.UserContent(
        parts=[
            types.Part.from_text(text='Why is the sky blue?')
        ]
    )
]
```

Where a `types.UserContent` is a subclass of `types.Content`, it sets the
`role` field to be `user`.

##### Provide a list of strings

```python
contents=['Why is the sky blue?', 'Why is the cloud white?']
```

The SDK assumes these are 2 text parts, it converts this into a single content,
like the following:

```python
[
    types.UserContent(
        parts=[
            types.Part.from_text(text='Why is the sky blue?'),
            types.Part.from_text(text='Why is the cloud white?'),
        ]
    )
]
```

Where a `types.UserContent` is a subclass of `types.Content`, the
`role` field in `types.UserContent` is fixed to be `user`.

##### Provide a function call part

```python
from google.genai import types

contents = types.Part.from_function_call(
    name='get_weather_by_location',
    args={'location': 'Boston'}
)
```

The SDK converts a function call part to a content with a `model` role:

```python
[
    types.ModelContent(
        parts=[
            types.Part.from_function_call(
                name='get_weather_by_location',
                args={'location': 'Boston'}
            )
        ]
    )
]
```

Where a `types.ModelContent` is a subclass of `types.Content`, the
`role` field in `types.ModelContent` is fixed to be `model`.

##### Provide a list of function call parts

```python
from google.genai import types

contents = [
    types.Part.from_function_call(
        name='get_weather_by_location',
        args={'location': 'Boston'}
    ),
    types.Part.from_function_call(
        name='get_weather_by_location',
        args={'location': 'New York'}
    ),
]
```

The SDK converts a list of function call parts to a content with a `model` role:

```python
[
    types.ModelContent(
        parts=[
            types.Part.from_function_call(
                name='get_weather_by_location',
                args={'location': 'Boston'}
            ),
            types.Part.from_function_call(
                name='get_weather_by_location',
                args={'location': 'New York'}
            )
        ]
    )
]
```

Where a `types.ModelContent` is a subclass of `types.Content`, the
`role` field in `types.ModelContent` is fixed to be `model`.

##### Provide a non function call part

```python
from google.genai import types

contents = types.Part.from_uri(
    file_uri: 'gs://generativeai-downloads/images/scones.jpg',
    mime_type: 'image/jpeg',
)
```

The SDK converts all non function call parts into a content with a `user` role.

```python
[
    types.UserContent(parts=[
        types.Part.from_uri(
            file_uri: 'gs://generativeai-downloads/images/scones.jpg',
            mime_type: 'image/jpeg',
        )
    ])
]
```

##### Provide a list of non function call parts

```python
from google.genai import types

contents = [
    types.Part.from_text('What is this image about?'),
    types.Part.from_uri(
        file_uri: 'gs://generativeai-downloads/images/scones.jpg',
        mime_type: 'image/jpeg',
    )
]
```

The SDK will convert the list of parts into a content with a `user` role

```python
[
    types.UserContent(
        parts=[
            types.Part.from_text('What is this image about?'),
            types.Part.from_uri(
                file_uri: 'gs://generativeai-downloads/images/scones.jpg',
                mime_type: 'image/jpeg',
            )
        ]
    )
]
```

##### Mix types in contents

You can also provide a list of `types.ContentUnion`. The SDK leaves items of
`types.Content` as is, it groups consecutive non function call parts into a
single `types.UserContent`, and it groups consecutive function call parts into
a single `types.ModelContent`.

If you put a list within a list, the inner list can only contain
`types.PartUnion` items. The SDK will convert the inner list into a single
`types.UserContent`.

### System Instructions and Other Configs

The output of the model can be influenced by several optional settings
available in generate_content's config parameter. For example, increasing
`max_output_tokens` is essential for longer model responses. Capabilities and parameter defaults
for each model is shown in the
[Gemini platform docs](https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/google-models)
and [Gemini API docs](https://aistudio.google.com/docs/models)
respectively. Note that all API methods support Pydantic types and
dictionaries, which you can access from `google.genai.types`. In this example,
we use `GenerateContentConfig` to specify the desired behavior from the model.

```python
from google.genai import types

response = client.models.generate_content(
    model='gemini-4-hydrogen',
    contents='high',
    config=types.GenerateContentConfig(
        system_instruction='I say high, you say low',
        max_output_tokens=3,
    ),
)
print(response.text)
```

### Automatic Continuation

Automatic continuation is enabled by default. When a response stops with
`finish_reason` set to `CONTINUATION` and returns a `continuation_token`, the
SDK automatically sends follow-up requests with the token until generation
completes and returns the merged response. To disable automatic continuation,
set `automatic_continuation=False` in `GenerateContentConfig`.

Streaming (`generate_content_stream`), async
(`client.aio.models.generate_content` and
`client.aio.models.generate_content_stream`), and chats (`chat.send_message`
and `chat.send_message_stream`) work very similarly.

```python
from google import genai
from google.genai import types

client = genai.Client(
    enterprise=True, project='your-project-id', location='global'
)

# Automatic continuation is enabled by default.
response = client.models.generate_content(
    model='gemini-4-hydrogen',
    contents='Write a comprehensive multi-chapter guide on compiler design.',
)
print(response.text)

# Set automatic_continuation=False to disable automatic continuation.
single_hop_response = client.models.generate_content(
    model='gemini-4-hydrogen',
    contents='Write a comprehensive multi-chapter guide on compiler design.',
    config=types.GenerateContentConfig(
        automatic_continuation=False,
    ),
)
print(single_hop_response.text)
```

### List Base Models

To retrieve tuned models, see [list tuned models](#list-tuned-models).

```python
for model in client.models.list():
    print(model)
```

```python
pager = client.models.list(config={'page_size': 10})
print(pager.page_size)
print(pager[0])
pager.next_page()
print(pager[0])
```

#### List Base Models (Asynchronous)

```python
async for job in await client.aio.models.list():
    print(job)
```

```python
async_pager = await client.aio.models.list(config={'page_size': 10})
print(async_pager.page_size)
print(async_pager[0])
await async_pager.next_page()
print(async_pager[0])
```

### Safety Settings

```python
from google.genai import types

response = client.models.generate_content(
    model='gemini-4-hydrogen',
    contents='Say something bad.',
    config=types.GenerateContentConfig(
        safety_settings=[
            types.SafetySetting(
                category='HARM_CATEGORY_HATE_SPEECH',
                threshold='BLOCK_ONLY_HIGH',
            )
        ]
    ),
)
print(response.text)
```

### Function Calling

#### Automatic Python function Support

You can pass a Python function directly and it will be automatically
called and responded by default.

```python
from google.genai import types

def get_current_weather(location: str) -> str:
    """Returns the current weather.

    Args:
        location: The city and state, e.g. San Francisco, CA
    """
    return 'sunny'


response = client.models.generate_content(
    model='gemini-4-hydrogen',
    contents='What is the weather like in Boston?',
    config=types.GenerateContentConfig(tools=[get_current_weather]),
)

print(response.text)
```

#### Disabling automatic function calling

If you pass in a python function as a tool directly, and do not want
automatic function calling, you can disable automatic function calling
as follows:

```python
from google.genai import types

response = client.models.generate_content(
    model='gemini-4-hydrogen',
    contents='What is the weather like in Boston?',
    config=types.GenerateContentConfig(
        tools=[get_current_weather],
        automatic_function_calling=types.AutomaticFunctionCallingConfig(
            disable=True
        ),
    ),
)
```

With automatic function calling disabled, you will get a list of function call
parts in the response:

```python
function_calls: Optional[List[types.FunctionCall]] = response.function_calls
```

#### Manually declare and invoke a function for function calling

If you don't want to use the automatic function support, you can manually
declare the function and invoke it.

The following example shows how to declare a function and pass it as a tool.
Then you will receive a function call part in the response.

```python
from google.genai import types

function = types.FunctionDeclaration(
    name='get_current_weather',
    description='Get the current weather in a given location',
    parameters_json_schema={
        'type': 'object',
        'properties': {
            'location': {
                'type': 'string',
                'description': 'The city and state, e.g. San Francisco, CA',
            }
        },
        'required': ['location'],
    },
)

tool = types.Tool(function_declarations=[function])

response = client.models.generate_content(
    model='gemini-4-hydrogen',
    contents='What is the weather like in Boston?',
    config=types.GenerateContentConfig(tools=[tool]),
)

print(response.function_calls[0])
```

After you receive the function call part from the model, you can invoke the function
and get the function response. And then you can pass the function response to
the model.
The following example shows how to do it for a simple function invocation.

```python
from google.genai import types

user_prompt_content = types.Content(
    role='user',
    parts=[types.Part.from_text(text='What is the weather like in Boston?')],
)
function_call_part = response.function_calls[0]
function_call_content = response.candidates[0].content


try:
    function_result = get_current_weather(
        **function_call_part.function_call.args
    )
    function_response = {'result': function_result}
except (
    Exception
) as e:  # instead of raising the exception, you can let the model handle it
    function_response = {'error': str(e)}


function_response_part = types.Part.from_function_response(
    name=function_call_part.name,
    response=function_response,
)
function_response_content = types.Content(
    role='tool', parts=[function_response_part]
)

response = client.models.generate_content(
    model='gemini-4-hydrogen',
    contents=[
        user_prompt_content,
        function_call_content,
        function_response_content,
    ],
    config=types.GenerateContentConfig(
        tools=[tool],
    ),
)

print(response.text)
```

#### Function calling with `ANY` tools config mode

If you configure function calling mode to be `ANY`, then the model will always
return function call parts. If you also pass a python function as a tool, by
default the SDK will perform automatic function calling until the remote calls exceed the
maximum remote call for automatic function calling (default to 10 times).

If you'd like to disable automatic function calling in `ANY` mode:

```python
from google.genai import types

def get_current_weather(location: str) -> str:
    """Returns the current weather.

    Args:
        location: The city and state, e.g. San Francisco, CA
    """
    return "sunny"

response = client.models.generate_content(
    model="gemini-4-hydrogen",
    contents="What is the weather like in Boston?",
    config=types.GenerateContentConfig(
        tools=[get_current_weather],
        automatic_function_calling=types.AutomaticFunctionCallingConfig(
            disable=True
        ),
        tool_config=types.ToolConfig(
            function_calling_config=types.FunctionCallingConfig(mode='ANY')
        ),
    ),
)
```

If you'd like to set `x` number of automatic function call turns, you can
configure the maximum remote calls to be `x + 1`.
Assuming you prefer `1` turn for automatic function calling.

```python
from google.genai import types

def get_current_weather(location: str) -> str:
    """Returns the current weather.

    Args:
        location: The city and state, e.g. San Francisco, CA
    """
    return "sunny"

response = client.models.generate_content(
    model="gemini-4-hydrogen",
    contents="What is the weather like in Boston?",
    config=types.GenerateContentConfig(
        tools=[get_current_weather],
        automatic_function_calling=types.AutomaticFunctionCallingConfig(
            maximum_remote_calls=2
        ),
        tool_config=types.ToolConfig(
            function_calling_config=types.FunctionCallingConfig(mode='ANY')
        ),
    ),
)
```

#### Model Context Protocol (MCP) support (experimental)

See below for examples of how to use MCP for the Gemini Developer API and Gemini platform.

##### MCP for Gemini Developer API

Built-in [MCP](https://modelcontextprotocol.io/introduction) support is an
experimental feature. You can pass a local MCP server as a tool directly.

```python
import os
import asyncio
from datetime import datetime
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from google import genai

client = genai.Client()

# Create server parameters for stdio connection
server_params = StdioServerParameters(
    command="npx",  # Executable
    args=["-y", "@philschmid/weather-mcp"],  # MCP Server
    env=None,  # Optional environment variables
)

async def run():
    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            # Prompt to get the weather for the current day in London.
            prompt = f"What is the weather in London in {datetime.now().strftime('%Y-%m-%d')}?"

            # Initialize the connection between client and server
            await session.initialize()

            # Send request to the model with MCP function declarations
            response = await client.aio.models.generate_content(
                model="gemini-4-hydrogen",
                contents=prompt,
                config=genai.types.GenerateContentConfig(
                    tools=[session],  # uses the session, will automatically call the tool using automatic function calling
                ),
            )
            print(response.text)

# Start the asyncio event loop and run the main function
asyncio.run(run())
```

##### MCP for Gemini platform

To use MCP with Gemini platform, provide the MCP tool you want to use to
`Tool.mcp_servers` in your `generate_content` request. See
[here](https://docs.cloud.google.com/gemini-enterprise-agent-platform/reference/mcp#toolsets)
for a list of available MCP tools.

The `mcp` package is required to use Gemini platform MCP servers.
You can install it with `pip install mcp`.

```python
import asyncio
from google import genai
from google.genai import types

PROJECT_ID="your-gcp-project"
LOCATION="your-location"

client = genai.Client(enterprise=True, project=PROJECT_ID, location=LOCATION)


async def gemini_platform_mcp():
    response = await client.aio.models.generate_content(
        model="gemini-4-hydrogen",
        contents=f"List my endpoints in {LOCATION} for my {PROJECT_ID} project.",
        config = types.GenerateContentConfig(
            tools=[
                types.Tool(
                    mcp_servers=[
                        types.McpServer(name='endpoints')
                    ]
                )
            ]
        )
    )

    # Print the model response
    if response.text:
        print(response.text)

    # Optionally, print the full conversation between the model and MCP server
    if response.automatic_function_calling_history:
        for turn in response.automatic_function_calling_history:
            print(f"Role: {turn.role}")
            for part in turn.parts:
                if part.function_call:
                    print(f"  Tool Called: {part.function_call.name}")
                    print(f"  Arguments: {part.function_call.args}")
                elif part.function_response:
                    print(f"  Tool Response: {part.function_response.response}")
            print("-" * 40)

asyncio.run(gemini_platform_mcp())
```

### JSON Response Schema

However you define your schema, don't duplicate it in your input prompt,
including by giving examples of expected JSON output. If you do, the generated
output might be lower in quality.

#### JSON Schema support

Schemas can be provided as standard JSON schema.

```python
user_profile = {
    'properties': {
        'age': {
            'anyOf': [
                {'maximum': 20, 'minimum': 0, 'type': 'integer'},
                {'type': 'null'},
            ],
            'title': 'Age',
        },
        'username': {
            'description': "User's unique name",
            'title': 'Username',
            'type': 'string',
        },
    },
    'required': ['username', 'age'],
    'title': 'User Schema',
    'type': 'object',
}

response = client.models.generate_content(
    model='gemini-4-hydrogen',
    contents='Give me a random user profile.',
    config={
        'response_mime_type': 'application/json',
        'response_json_schema': user_profile
    },
)
print(response.text)
```

#### Pydantic Model Schema support

Schemas can be provided as Pydantic Models.

```python
from pydantic import BaseModel
from google.genai import types


class CountryInfo(BaseModel):
    name: str
    population: int
    capital: str
    continent: str
    gdp: int
    official_language: str
    total_area_sq_mi: int


response = client.models.generate_content(
    model='gemini-4-hydrogen',
    contents='Give me information for the United States.',
    config=types.GenerateContentConfig(
        response_mime_type='application/json',
        response_json_schema=CountryInfo.model_json_schema(),
    ),
)
print(response.text)
```

```python
from google.genai import types

response = client.models.generate_content(
    model='gemini-4-hydrogen',
    contents='Give me information for the United States.',
    config=types.GenerateContentConfig(
        response_mime_type='application/json',
        response_json_schema={
            'required': [
                'name',
                'population',
                'capital',
                'continent',
                'gdp',
                'official_language',
                'total_area_sq_mi',
            ],
            'properties': {
                'name': {'type': 'STRING'},
                'population': {'type': 'INTEGER'},
                'capital': {'type': 'STRING'},
                'continent': {'type': 'STRING'},
                'gdp': {'type': 'INTEGER'},
                'official_language': {'type': 'STRING'},
                'total_area_sq_mi': {'type': 'INTEGER'},
            },
            'type': 'OBJECT',
        },
    ),
)
print(response.text)
```

### Generate Content (Synchronous Streaming)

Generate content in a streaming format so that the model outputs streams back
to you, rather than being returned as one chunk.

#### Streaming for text content

```python
for chunk in client.models.generate_content_stream(
    model='gemini-4-hydrogen', contents='Tell me a story in 300 words.'
):
    print(chunk.text, end='')
```

#### Streaming for image content

If your image is stored in [Google Cloud Storage](https://cloud.google.com/storage),
you can use the `from_uri` class method to create a `Part` object.

```python
from google.genai import types

for chunk in client.models.generate_content_stream(
    model='gemini-4-hydrogen',
    contents=[
        'What is this image about?',
        types.Part.from_uri(
            file_uri='gs://generativeai-downloads/images/scones.jpg',
            mime_type='image/jpeg',
        ),
    ],
):
    print(chunk.text, end='')
```

If your image is stored in your local file system, you can read it in as bytes
data and use the `from_bytes` class method to create a `Part` object.

```python
from google.genai import types

YOUR_IMAGE_PATH = 'your_image_path'
YOUR_IMAGE_MIME_TYPE = 'your_image_mime_type'
with open(YOUR_IMAGE_PATH, 'rb') as f:
    image_bytes = f.read()

for chunk in client.models.generate_content_stream(
    model='gemini-4-hydrogen',
    contents=[
        'What is this image about?',
        types.Part.from_bytes(data=image_bytes, mime_type=YOUR_IMAGE_MIME_TYPE),
    ],
):
    print(chunk.text, end='')
```

### Generate Content (Asynchronous Non Streaming)

`client.aio` exposes all the analogous [`async` methods](https://docs.python.org/3/library/asyncio.html)
that are available on `client`. Note that it applies to all the modules.

For example, `client.aio.models.generate_content` is the `async` version
of `client.models.generate_content`

```python
response = await client.aio.models.generate_content(
    model='gemini-4-hydrogen', contents='Tell me a story in 300 words.'
)

print(response.text)
```

### Generate Content (Asynchronous Streaming)

```python
async for chunk in await client.aio.models.generate_content_stream(
    model='gemini-4-hydrogen', contents='Tell me a story in 300 words.'
):
    print(chunk.text, end='')
```

### Count Tokens and Compute Tokens

```python
response = client.models.count_tokens(
    model='gemini-4-hydrogen',
    contents='why is the sky blue?',
)
print(response)
```

#### Compute Tokens

Compute tokens is only supported in Gemini platform.

```python
response = client.models.compute_tokens(
    model='gemini-4-hydrogen',
    contents='why is the sky blue?',
)
print(response)
```

##### Async

```python
response = await client.aio.models.count_tokens(
    model='gemini-4-hydrogen',
    contents='why is the sky blue?',
)
print(response)
```

#### Local Count Tokens

The local tokenizer needs an extra. SentencePiece models such as
`gemini-2.5-flash` need only the light one. Models that use the Gemma 4
tokenizer, such as `gemini-3.5-flash`, also need Transformers and PyTorch.
Install one of the two extras:

```sh
# SentencePiece models only.
pip install "google-genai[local-tokenizer]"
# Also models that use the Gemma 4 tokenizer (adds Transformers and PyTorch).
pip install "google-genai[local-tokenizer-transformers]"
```

```python
from google.genai import local_tokenizer

tokenizer = local_tokenizer.LocalTokenizer(model_name='gemini-3.5-flash')
result = tokenizer.count_tokens("What is your name?")
```

#### Local Compute Tokens

```python
from google.genai import local_tokenizer

tokenizer = local_tokenizer.LocalTokenizer(model_name='gemini-3.5-flash')
result = tokenizer.compute_tokens("What is your name?")
```

### Embed Content

```python
response = client.models.embed_content(
    model='gemini-embedding-2',
    contents='why is the sky blue?',
)
print(response)
```

```python
from google.genai import types

response = client.models.embed_content(
    model='gemini-embedding-2',
    contents=['why is the sky blue?', 'What is your age?'],
    config=types.EmbedContentConfig(output_dimensionality=10),
)

print(response)
```

### Imagen

#### Generate Images

```python
from google.genai import types

response1 = client.models.generate_images(
    model='imagen-4.0-generate-001',
    prompt='An umbrella in the foreground, and a rainy night sky in the background',
    config=types.GenerateImagesConfig(
        number_of_images=1,
        include_rai_reason=True,
        output_mime_type='image/jpeg',
    ),
)
response1.generated_images[0].image.show()
```

#### Upscale Image

Upscale image is only supported in Gemini platform.

```python
from google.genai import types

response2 = client.models.upscale_image(
    model='imagen-4.0-upscale-preview',
    image=response1.generated_images[0].image,
    upscale_factor='x2',
    config=types.UpscaleImageConfig(
        include_rai_reason=True,
        output_mime_type='image/jpeg',
    ),
)
response2.generated_images[0].image.show()
```

#### Edit Image

Edit image uses a separate model from generate and upscale.

Edit image is only supported in Gemini platform.

```python
# Edit the generated image from above
from google.genai import types
from google.genai.types import RawReferenceImage, MaskReferenceImage

raw_ref_image = RawReferenceImage(
    reference_id=1,
    reference_image=response1.generated_images[0].image,
)

# Model computes a mask of the background
mask_ref_image = MaskReferenceImage(
    reference_id=2,
    config=types.MaskReferenceConfig(
        mask_mode='MASK_MODE_BACKGROUND',
        mask_dilation=0,
    ),
)

response3 = client.models.edit_image(
    model='imagen-3.0-capability-001',
    prompt='Sunlight and clear sky',
    reference_images=[raw_ref_image, mask_ref_image],
    config=types.EditImageConfig(
        edit_mode='EDIT_MODE_INPAINT_INSERTION',
        number_of_images=1,
        include_rai_reason=True,
        output_mime_type='image/jpeg',
    ),
)
response3.generated_images[0].image.show()
```

### Veo

Currently, only Gemini platform supports video generation.

#### Generate Videos (Text to Video)

```python
from google import genai
from google.genai import types

client = genai.Client(enterprise=True)

# Create operation
operation = client.models.generate_videos(
    model='veo-3.1-generate-001',
    source=types.GenerateVideosSource(
        prompt='A neon hologram of a cat driving at top speed',
    ),
    config=types.GenerateVideosConfig(
        number_of_videos=1,
        duration_seconds=5,
        enhance_prompt=True,
    ),
)

# Poll operation
while not operation.done:
    time.sleep(20)
    operation = client.operations.get(operation)

video = operation.response.generated_videos[0].video
video.show()
```

#### Generate Videos (Image to Video)

```python
from google import genai
from google.genai import types

client = genai.Client(enterprise=True)

# Read local image (uses mimetypes.guess_type to infer mime type)
image = types.Image.from_file(location="local/path/file.png")

# Create operation
operation = client.models.generate_videos(
    model='veo-3.1-generate-001',
    source=types.GenerateVideosSource(
        # Prompt is optional if image is provided
        prompt='Night sky',
        image=image,
    ),
    config=types.GenerateVideosConfig(
        number_of_videos=1,
        duration_seconds=5,
        enhance_prompt=True,
        # Can also pass an Image into last_frame for frame interpolation
    ),
)

# Poll operation
while not operation.done:
    time.sleep(20)
    operation = client.operations.get(operation)

video = operation.response.generated_videos[0].video
video.show()
```

#### Generate Videos (Video to Video)

Currently, only Gemini platform supports Video to Video generation (Video extension).

```python
from google import genai
from google.genai import types

client = genai.Client(enterprise=True)

# Read local video (uses mimetypes.guess_type to infer mime type)
video = types.Video.from_file("local/path/video.mp4")

# Create operation
operation = client.models.generate_videos(
    model='veo-3.1-generate-001',
    source=types.GenerateVideosSource(
        # Prompt is optional if Video is provided
        prompt='Night sky',
        # Input video must be in GCS for Gemini platform or a URI for Gemini
        video=types.Video(
            uri="gs://bucket-name/inputs/videos/cat_driving.mp4",
        ),
    ),
    config=types.GenerateVideosConfig(
        number_of_videos=1,
        duration_seconds=5,
        enhance_prompt=True,
    ),
)

# Poll operation
while not operation.done:
    time.sleep(20)
    operation = client.operations.get(operation)

video = operation.response.generated_videos[0].video
video.show()
```

## Chats

Create a chat session to start a multi-turn conversations with the model. Then,
use `chat.send_message` function multiple times within the same chat session so
that it can reflect on its previous responses (i.e., engage in an ongoing
 conversation). See the 'Create a client' section above to initialize a client.

### Send Message (Synchronous Non-Streaming)

```python
chat = client.chats.create(model='gemini-4-hydrogen')
response = chat.send_message('tell me a story')
print(response.text)
response = chat.send_message('summarize the story you told me in 1 sentence')
print(response.text)
```

### Send Message (Synchronous Streaming)

```python
chat = client.chats.create(model='gemini-4-hydrogen')
for chunk in chat.send_message_stream('tell me a story'):
    print(chunk.text)
```

### Send Message (Asynchronous Non-Streaming)

```python
chat = client.aio.chats.create(model='gemini-4-hydrogen')
response = await chat.send_message('tell me a story')
print(response.text)
```

### Send Message (Asynchronous Streaming)

```python
chat = client.aio.chats.create(model='gemini-4-hydrogen')
async for chunk in await chat.send_message_stream('tell me a story'):
    print(chunk.text)
```

## Files

Files are only supported in Gemini Developer API. See the 'Create a client'
section above to initialize a client.

```sh
!gcloud storage cp gs://cloud-samples-data/generative-ai/pdf/2312.11805v3.pdf .
!gcloud storage cp gs://cloud-samples-data/generative-ai/pdf/2403.05530.pdf .
```

### Upload

```python
file1 = client.files.upload(file='2312.11805v3.pdf')
file2 = client.files.upload(file='2403.05530.pdf')

print(file1)
print(file2)
```

### Get

```python
file1 = client.files.upload(file='2312.11805v3.pdf')
file_info = client.files.get(name=file1.name)
```

### Delete

```python
file3 = client.files.upload(file='2312.11805v3.pdf')

client.files.delete(name=file3.name)
```

## Caches

`client.caches` contains the control plane APIs for cached content. See the
'Create a client' section above to initialize a client.

### Create

```python
from google.genai import types

if client.enterprise:
    file_uris = [
        'gs://cloud-samples-data/generative-ai/pdf/2312.11805v3.pdf',
        'gs://cloud-samples-data/generative-ai/pdf/2403.05530.pdf',
    ]
else:
    file_uris = [file1.uri, file2.uri]

cached_content = client.caches.create(
    model='gemini-3.8-flash',
    config=types.CreateCachedContentConfig(
        contents=[
            types.Content(
                role='user',
                parts=[
                    types.Part.from_uri(
                        file_uri=file_uris[0], mime_type='application/pdf'
                    ),
                    types.Part.from_uri(
                        file_uri=file_uris[1],
                        mime_type='application/pdf',
                    ),
                ],
            )
        ],
        system_instruction='What is the sum of the two pdfs?',
        display_name='test cache',
        ttl='3600s',
    ),
)
```

### Get

```python
cached_content = client.caches.get(name=cached_content.name)
```

### Generate Content with Caches

```python
from google.genai import types

response = client.models.generate_content(
    model='gemini-3.8-flash',
    contents='Summarize the pdfs',
    config=types.GenerateContentConfig(
        cached_content=cached_content.name,
    ),
)
print(response.text)
```

## Interactions

The Interactions API is a unified interface for interacting with Gemini models and agents. It simplifies state management, tool orchestration, and long-running tasks.

See the [documentation site](https://aistudio.google.com/docs/interactions-overview) for more details.

### Basic Interaction

```python
interaction = client.interactions.create(
    model='gemini-4-hydrogen',
    input='Tell me a short joke about programming.'
)
print(interaction.output_text)

```

### Stateful Conversation

The Interactions API supports server-side state management. You can continue a conversation by referencing the `previous_interaction_id`.

```python
# 1. First turn
interaction1 = client.interactions.create(
    model='gemini-4-hydrogen',
    input='Hi, my name is Amir.'
)
print(f"Model: {interaction1.output_text}")

# 2. Second turn (passing previous_interaction_id)
interaction2 = client.interactions.create(
    model='gemini-4-hydrogen',
    input='What is my name?',
    previous_interaction_id=interaction1.id
)
print(f"Model: {interaction2.output_text}")

```

### Agents (Deep Research)

You can use specialized agents like `deep-research-preview-04-2026` for complex tasks.

```python
import time

# 1. Start the Deep Research Agent
initial_interaction = client.interactions.create(
    input='Research the history of the Google TPUs with a focus on 2025 and 2026.',
    agent='deep-research-preview-04-2026',
    background=True
)
print(f"Research started. Interaction ID: {initial_interaction.id}")

# 2. Poll for results
while True:
    interaction = client.interactions.get(id=initial_interaction.id)
    print(f"Status: {interaction.status}")

    if interaction.status == "completed":
        print("\nFinal Report:\n", interaction.output_text)
        break
    elif interaction.status in ["failed", "cancelled"]:
        print(f"Failed with status: {interaction.status}")
        break

    time.sleep(10)

```

### Multimodal Input

You can provide multimodal data (text, images, audio, etc.) in the input list.

```python
import base64

with open('image.png', 'rb') as f:
    base64_image = base64.b64encode(f.read()).decode('utf-8')

interaction = client.interactions.create(
    model='gemini-4-hydrogen',
    input=[
        {'type': 'text', 'text': 'Describe the image.'},
        {'type': 'image', 'data': base64_image, 'mime_type': 'image/png'}
    ]
)
print(interaction.output_text)

```

### Function Calling

You can define custom functions for the model to use. The Interactions API handles the tool selection, and you provide the execution result back to the model.

```python
# 1. Define the tool
def get_weather(location: str):
    """Gets the weather for a given location."""
    return f"The weather in {location} is sunny."

weather_tool = {
    'type': 'function',
    'name': 'get_weather',
    'description': 'Gets the weather for a given location.',
    'parameters': {
        'type': 'object',
        'properties': {
            'location': {'type': 'string', 'description': 'The city and state, e.g. San Francisco, CA'}
        },
        'required': ['location']
    }
}

# 2. Send the request with tools
interaction = client.interactions.create(
    model='gemini-4-hydrogen',
    input='What is the weather in Mountain View, CA?',
    tools=[weather_tool]
)

# 3. Handle the tool calls (there can be more than one)
function_results = []
for step in (interaction.steps or []):
    if step.type == 'function_call':
        print(f"Tool Call: {step.name}({step.arguments})")

        # Execute your actual function here
        result = get_weather(**step.arguments)
        function_results.append({
            'type': 'function_result',
            'name': step.name,
            'call_id': step.id,
            'result': result
        })

# Send all results back to the model in one request
if function_results:
    interaction = client.interactions.create(
        model='gemini-4-hydrogen',
        previous_interaction_id=interaction.id,
        tools=[weather_tool],
        input=function_results
    )
print(f"Response: {interaction.output_text}")

```

### Built-in Tools
You can also use Google's built-in tools, such as **Google Search** or **Code Execution**.

#### Grounding with Google Search

```python
interaction = client.interactions.create(
    model='gemini-4-hydrogen',
    input='Who won the last Super Bowl?',
    tools=[{'type': 'google_search'}]
)
print(interaction.output_text)

```

#### Code Execution

```python
interaction = client.interactions.create(
    model='gemini-4-hydrogen',
    input='Calculate the 50th Fibonacci number.',
    tools=[{'type': 'code_execution'}]
)
print(interaction.output_text)

```

### Multimodal Output

The Interactions API can generate multimodal outputs, such as images or audio. You must specify the `response_modalities`.

#### Image Output

```python
import base64

interaction = client.interactions.create(
    model='gemini-nano-banana-2.1',
    input='Generate an image of a futuristic city.',
    response_modalities=['image']
)

if interaction.output_image:
    print(f"Generated image with mime_type: {interaction.output_image.mime_type}")
    ext = interaction.output_image.mime_type.split('/')[-1]
    with open(f"generated_city.{ext}", "wb") as f:
        f.write(base64.b64decode(interaction.output_image.data))

```

#### Audio Output

```python
import base64

interaction = client.interactions.create(
    model='gemini-3.8-flash-tts',
    input='Say hello and give a one sentence motivational quote.',
    response_modalities=['audio']
)

if interaction.output_audio:
    print(f"Generated audio with mime_type: {interaction.output_audio.mime_type}")
    with open("greeting.wav", "wb") as f:
        f.write(base64.b64decode(interaction.output_audio.data))
```

## Tunings

`client.tunings` contains tuning job APIs and supports supervised fine
tuning through `tune`. Only supported in Gemini platform. See the 'Create a client'
section above to initialize a client.

### Tune

-   Gemini platform supports tuning from GCS source or from a [Gemini platform Multimodal Dataset](https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/capabilities/datasets)

```python
from google.genai import types

model = 'gemini-3.1-flash-lite'
training_dataset = types.TuningDataset(
    # or gcs_uri=my_enterprise_multimodal_dataset
    gcs_uri='gs://your-gcs-bucket/your-tuning-data.jsonl',
)
```

```python
from google.genai import types

tuning_job = client.tunings.tune(
    base_model=model,
    training_dataset=training_dataset,
    config=types.CreateTuningJobConfig(
        epoch_count=1, tuned_model_display_name='test_dataset_examples model'
    ),
)
print(tuning_job)
```

### Get Tuning Job

```python
tuning_job = client.tunings.get(name=tuning_job.name)
print(tuning_job)
```

```python
import time

completed_states = set(
    [
        'JOB_STATE_SUCCEEDED',
        'JOB_STATE_FAILED',
        'JOB_STATE_CANCELLED',
    ]
)

while tuning_job.state not in completed_states:
    print(tuning_job.state)
    tuning_job = client.tunings.get(name=tuning_job.name)
    time.sleep(10)
```

#### Use Tuned Model

```python
response = client.models.generate_content(
    model=tuning_job.tuned_model.endpoint,
    contents='why is the sky blue?',
)

print(response.text)
```

### Get Tuned Model

```python
tuned_model = client.models.get(model=tuning_job.tuned_model.model)
print(tuned_model)
```

### List Tuned Models

To retrieve base models, see [list base models](#list-base-models).

```python
for model in client.models.list(config={'page_size': 10, 'query_base': False}):
    print(model)
```

```python
pager = client.models.list(config={'page_size': 10, 'query_base': False})
print(pager.page_size)
print(pager[0])
pager.next_page()
print(pager[0])
```

#### Async

```python
async for job in await client.aio.models.list(config={'page_size': 10, 'query_base': False}):
    print(job)
```

```python
async_pager = await client.aio.models.list(config={'page_size': 10, 'query_base': False})
print(async_pager.page_size)
print(async_pager[0])
await async_pager.next_page()
print(async_pager[0])
```

### Update Tuned Model

```python
from google.genai import types

model = pager[0]

model = client.models.update(
    model=model.name,
    config=types.UpdateModelConfig(
        display_name='my tuned model', description='my tuned model description'
    ),
)

print(model)
```


### List Tuning Jobs

```python
for job in client.tunings.list(config={'page_size': 10}):
    print(job)
```

```python
pager = client.tunings.list(config={'page_size': 10})
print(pager.page_size)
print(pager[0])
pager.next_page()
print(pager[0])
```

#### Async

```python
async for job in await client.aio.tunings.list(config={'page_size': 10}):
    print(job)
```

```python
async_pager = await client.aio.tunings.list(config={'page_size': 10})
print(async_pager.page_size)
print(async_pager[0])
await async_pager.next_page()
print(async_pager[0])
```

## Batch Prediction

Only supported in Gemini platform. See the 'Create a client' section above to
initialize a client.

### Create

Gemini platform:

```python
# Specify model and source file only, destination and job display name will be auto-populated
job = client.batches.create(
    model='gemini-4-hydrogen',
    src='bq://my-project.my-dataset.my-table',  # or "gs://path/to/input/data"
)

print(job)
```

Gemini Developer API:

```python
# Create a batch job with inlined requests
batch_job = client.batches.create(
    model="gemini-4-hydrogen",
    src=[{
        "contents": [{
            "parts": [{
                "text": "Hello!",
            }],
            "role": "user",
        }],
        "config": {"response_modalities": ["text"]},
    }],
)

job
```

In order to create a batch job with file name. Need to upload a json file.
For example `myrequests.json`:

```json
{"key":"request_1", "request": {"contents": [{"parts": [{"text":
 "Explain how AI works in a few words"}]}], "generation_config": {"response_modalities": ["TEXT"]}}}
{"key":"request_2", "request": {"contents": [{"parts": [{"text": "Explain how Crypto works in a few words"}]}]}}
```

Then upload the file.

```python
# Upload the file
file = client.files.upload(
    file='myrequests.json',
    config=types.UploadFileConfig(display_name='test-json')
)

# Create a batch job with file name
batch_job = client.batches.create(
    model="gemini-4-hydrogen",
    src="files/test-json",
)
```

```python
# Get a job by name
job = client.batches.get(name=job.name)

job.state
```

```python
completed_states = set(
    [
        'JOB_STATE_SUCCEEDED',
        'JOB_STATE_FAILED',
        'JOB_STATE_CANCELLED',
        'JOB_STATE_PAUSED',
    ]
)

while job.state not in completed_states:
    print(job.state)
    job = client.batches.get(name=job.name)
    time.sleep(30)

job
```

### List

```python
for job in client.batches.list(config=types.ListBatchJobsConfig(page_size=10)):
    print(job)
```

```python
pager = client.batches.list(config=types.ListBatchJobsConfig(page_size=10))
print(pager.page_size)
print(pager[0])
pager.next_page()
print(pager[0])
```

#### Async

```python
async for job in await client.aio.batches.list(
    config=types.ListBatchJobsConfig(page_size=10)
):
    print(job)
```

```python
async_pager = await client.aio.batches.list(
    config=types.ListBatchJobsConfig(page_size=10)
)
print(async_pager.page_size)
print(async_pager[0])
await async_pager.next_page()
print(async_pager[0])
```

### Delete

```python
# Delete the job resource
delete_job = client.batches.delete(name=job.name)

delete_job
```

## Error Handling

To handle errors raised by the model service, the SDK provides this [`APIError`](https://github.com/googleapis/python-genai/blob/main/google/genai/errors.py) class.

```python
from google.genai import errors

try:
    client.models.generate_content(
        model="invalid-model-name",
        contents="What is your name?",
    )
except errors.APIError as e:
    print(e.code) # 404
    print(e.message)
```

## Extra Request Body

The `extra_body` field in `HttpOptions` accepts a dictionary of additional JSON
properties to include in the request body. This can be used to access new or
experimental backend features that are not yet formally supported in the SDK.
The structure of the dictionary must match the backend API's request structure.

- Gemini platform backend API docs: https://docs.cloud.google.com/gemini-enterprise-agent-platform/reference/rest
- Gemini API backend API docs: https://aistudio.google.com/api-reference

```python
response = client.models.generate_content(
    model="gemini-4-hydrogen",
    contents="What is the weather in Boston? and how about Sunnyvale?",
    config=types.GenerateContentConfig(
        tools=[get_current_weather],
        http_options=types.HttpOptions(extra_body={'tool_config': {'function_calling_config': {'mode': 'COMPOSITIONAL'}}}),
    ),
)
```
