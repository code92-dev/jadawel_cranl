# One account for Labib and Jadawel

Labib (labib.bot) and Jadawel belong to the same company. Someone who presses
"Connect" in Labib is not asked anything here: their Jadawel account is found or made,
Labib gets a workspace of its own, and its agents can build apps in it at once.

It is off until `JADAWEL_LABIB_PUBLIC_KEY` is set. Labib then falls back to the consent
page that every other AI app uses (`docs/MCP_SIGN_IN.md`).

## What happens

1. Labib starts its usual OAuth request to `/mcp`, and asks its own server for a
   *pass*: a signed note that says who the person is and which request it is for.
2. The browser opens `https://<jadawel>/labib#pass=…&request=…`. What stands behind the
   `#` never reaches a server or a log.
3. The page posts both to `POST /api/arabase/labib/`, which answers with a session and
   the address to go back to, code included.

"Continue with Labib" on the login page works the same way without a request: it opens
`<JADAWEL_LABIB_URL>/jadawel?next=<page>`, and Labib sends the person back with a pass.

## The pass

`v1.<payload>.<signature>`, both unpadded base64url. The signature is Ed25519 over
`labib-jadawel-pass-v1\n` and the payload's bytes. The payload is JSON:

| Key | Meaning |
|---|---|
| `i` | The pass's own id, so it works once |
| `s` | The account's id at Labib |
| `m` | Its email address, which Labib has confirmed |
| `n` | The person's name, optional |
| `l` | `ar` or `en` |
| `c` | The PKCE challenge of the request it may answer. Absent: it only signs in |
| `e` | When it runs out, Unix seconds, at most 15 minutes ahead |

Labib's server keeps the private key. Jadawel has the public one and can't make a pass.
A new key pair replaces the old one at once: change both servers together.

## Which account

| Situation | What happens |
|---|---|
| The Labib account came here before | The same Jadawel account, whatever its address is now |
| A Jadawel account with the same confirmed address | It is linked |
| That account belongs to staff, has two-factor authentication, or never confirmed its address | The person signs in to it once; then it goes on by itself |
| The browser is signed in to another account | The person chooses. Staying there leads to the consent page and links nothing |
| None of these | A new account without a password. The person can set one under My settings → Password, which leaves Labib connected. "Forgot password" also sets one, but signs connected apps out |

A pass never links or connects the account a browser happens to be signed in to.
Otherwise a link from a stranger, with the stranger's own pass, could open it for them.

## What Labib gets

A workspace named «لبيب» or "Labib" with one database, where every app Labib makes is kept. It is the workspace Labib already
has, else one with that name where the person is alone, else a new one: never one with
other work in it. The tools are reading and changing databases and pages, and undoing.
Deleting is left out; the person can add it under Settings → Connected assistants, and
it stays when they connect again.

Someone new also finds it after "Continue with Labib", before connecting anything.

A connection made this way has a `LabibConnection` row. The name of a connection says
nothing, because any app can call itself Labib.

**Interactive pages** made through such a connection are approved in the person's name,
with what the person may do themselves. These still wait for the person:

- a page with a public link;
- a page that may load things from elsewhere;
- a page whose approval the person took back, until they approve it again.

## An app inside Labib

Labib lists the pages of its workspace (`list_page_views` without a table) and opens one
in its own window: it signs in with a pass that has only `next`, then shows
`/page/<view id>`. Its window adds `LabibApp/<version>` to the user agent, and the page
then leaves out Jadawel's bar (`modules/arabase/labib/inside.js`) and tells the app where
it is: `<html data-in-labib>` in the app's own document. That name decides how the page
looks and nothing else. The window also sets the `i18n-language` cookie to Labib's
language, so the app opens in the same one.

## Where it is

| Part | File |
|---|---|
| The pass | `backend/src/arabase/labib/passes.py` |
| Accounts, workspace, connection | `backend/src/arabase/labib/handler.py` |
| API | `backend/src/arabase/api/labib/` |
| The page and the login button | `web-frontend/modules/arabase/pages/labib.vue`, `modules/arabase/labib/` |
| Approving pages | `PageAppHandler.approve_for_owner` |
| Labib's side | `labib/server/src/services/jadawel.ts` in Labib's repository |
