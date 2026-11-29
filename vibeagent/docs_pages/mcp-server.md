# MCP server

The hosted site is also an MCP server. An AI agent that speaks the Model Context Protocol can read your architecture maps, search your functions, and manage your tracked repositories.

## Connection details

| Setting | Value |
|---|---|
| Address | `{{SITE}}/mcp` |
| Transport | Streamable HTTP |
| Authentication | An [API key](/docs/api-keys), sent as `Authorization: Bearer <key>` |
| Offers | Tools only |

## Connect Claude Code

Create an API key, then:

```bash
claude mcp add --transport http vibe-agent {{SITE}}/mcp --header "Authorization: Bearer vibe_your_key_here"
```

Ask the agent to list your repositories to confirm it works.

## Connect another client

Any client that supports Streamable HTTP and lets you set a request header can connect. Give it the address above and the `Authorization` header. A typical configuration entry:

```json
{
  "mcpServers": {
    "vibe-agent": {
      "type": "http",
      "url": "{{SITE}}/mcp",
      "headers": { "Authorization": "Bearer vibe_your_key_here" }
    }
  }
}
```

The exact file and field names depend on the client; check its documentation.

> **Note:** The server authenticates with an API key, not with MCP's own sign-in flow. A client that can only connect through that sign-in flow cannot use it yet.

## Tools

| Tool | What it does | Changes anything? |
|---|---|---|
| `list_repositories` | Lists tracked repositories with id, branch, mapped commit and status | No |
| `get_architecture_map` | Returns the map index: every module with its responsibility and dependencies | No |
| `get_module` | Returns one module's interface, dependencies, users, tests and change history | No |
| `find_function` | Searches every function by words in its name and description | No |
| `list_duplicates` | Returns functions that are copies or near copies of each other | No |
| `add_repository` | Starts tracking a public GitHub repository, optionally on a named branch | Yes |
| `refresh_repository` | Fetches the tracked branch again and rebuilds the map | Yes |
| `remove_repository` | Stops tracking a repository and deletes the site's copy | Yes |

The reading tools return Markdown, the same text that is in a repository's `.vibe/` folder.

## Naming a repository

Tools that take a `repository` accept any of:

- its id from `list_repositories`, such as `3`;
- `owner/name`;
- `owner/name@branch`, when you track more than one branch of the same repository.

If a name matches several tracked branches, the tool says so and lists them.

## How an agent should use it

A good pattern before changing code:

1. `get_architecture_map` to see the modules and how they depend on each other.
2. `get_module` for each module the change touches, to learn its interface and who uses it.
3. `find_function` before writing a new function, to check one does not already exist.

The map describes the commit shown by `list_repositories`. If the branch has moved on GitHub, call `refresh_repository` and wait for the status to return to ready.

> **Note:** The site only knows what has been pushed to GitHub. For code that is unpushed or private, generate the map locally and let the agent read the `.vibe/` folder directly. See [Agents working in a repository](/docs/agents-in-a-repo).

## Protocol details

The server is stateless and answers each request with a single JSON response. It accepts clients that open with `initialize` and clients of the 2026-07-28 revision, which send their protocol version with every request and begin with `server/discover`. It offers no event stream, so `GET` on the address returns 405.

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| Status 401 | The key is missing, mistyped or revoked. The header must read `Authorization: Bearer vibe_...`. |
| Status 403 | The request came from a web page on another site. Browser-based clients on other origins are refused. |
| Status 429 | More than 120 requests in a minute on one key. |
| A tool says the repository has no map yet | It is still being fetched, or the fetch failed. Call `list_repositories` to see which. |

## Next steps

- [API keys](/docs/api-keys)
- [REST API](/docs/rest-api)
