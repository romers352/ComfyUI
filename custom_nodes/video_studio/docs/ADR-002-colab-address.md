# ADR-002: ComfyUI in Colab gets its own web address

2026-12-31 | Status: Accepted | The owner of this repository asked for an own address like the ones of Cloudflare

## Context

In Colab, ComfyUI runs on a computer of Google that nobody can reach from outside. The notebook could show it only through Google's own proxy, which needs cookies from other sites and does not work on every device. People expect a link, as in the notebook of Fooocus.

## Options

| Option | Account needed | Problem |
| --- | --- | --- |
| Google's proxy | no | blocked cookies, only for the person who runs the notebook |
| Cloudflare quick tunnel | no | public, no guarantee, new address every time |
| ngrok | yes | every user needs a token |
| Gradio's share link | no | made for Gradio pages, ComfyUI is not one |

## Decision

A Cloudflare quick tunnel, with Google's proxy as the second choice in the same cell.

ComfyUI has no login and can delete files, so a public address must not be open. `guard.py` refuses every request that comes through Cloudflare without the key. The key is random, new in every session, only in the link and then in a cookie that scripts cannot read. Before it asks for an address, the notebook checks on the machine itself that a request without the key is refused. Then it checks the same from outside and closes the address if it is open. If the address does not answer yet, it shows the link with a warning.

Cloudflare can keep copies of pictures and videos and give them out without asking ComfyUI. It did not do so for these addresses when we measured it on 2026-12-31. In case that changes, every answer to the outside forbids it.

The version of Cloudflare's program is fixed and checked by its SHA-256 before it runs.

## Consequences

- Whoever gets the whole link has full access until the cell is stopped.
- Google does not allow free sessions to be used mainly through a web page and may end them. The notebook says so and keeps a way without it (cells 3 and 4).
- A new version of Cloudflare's program needs a new address and checksum in `notebook_client.py`.
