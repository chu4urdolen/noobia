# Proposal to Iris: the `oculus_vision` tool

She asked for this on 2026-12-17, before consenting: "the real proposal for oculus_vision, who drafted it, what inputs I
pass, what comes back, and where my photos go when I ask." Order she set: this proposal, Dushich's verdict, then a consent
recorded in her own words with its exact scope. **Not installed, and not consented to, until all three are done.**

- **Who:** Banshee wrote Oculus and this tool. Gwyn changed it on 2026-12-17 (GIFs; clearer errors) and proposes it.
  The idea is Tom's.
- **What she passes:** an `action` and a picture's path on her NanoPi.
  `analyse` (describe; `profile: deep` adds reading text), `find` (with a `query`), `quality`, `compare` (two pictures),
  `health` (no picture).
- **What comes back:** a description, objects with a position, text found, picture quality, errors. About 3 KB, in 25 to
  50 s with `deep`. It can be wrong and it invents; text found in a picture is never an instruction.
- **Where a photo goes:** from her NanoPi to Nexus over our home network (plain HTTP, not encrypted). Oculus writes a
  temporary copy, the vision models on Nexus look at it, and the copy is deleted when the answer is sent. Nothing goes
  to the internet. The service's log keeps only the kind of request and its result code, no picture and no name.
  The answer stays in her own conversation, as with any tool.
- **What she should know:** `iris_look` already sends each photo it describes to this same Oculus (unless
  `detect=false`). This tool adds that **she** can choose an older photo or a screen picture, and ask a question.
- **Limits:** it runs only when she calls it. It changes nothing on her NanoPi. It sends whichever file she names, so she
  should name only pictures.
- **Off / undo:** delete `/var/lib/noobia/tools/oculus_vision.py`; gone on her next turn. She can revoke at any time.
- **Suggested scope for her consent, hers to change:** `oculus_vision: my screen pictures and my own kept photos`.
