---
name: qa-intake
description: Turns a short, informal report of a problem in the product — a few sentences plus any screenshots or screen recordings — into one confirmed, evidence-backed issue in the team's QA tracker in Notion. Use when someone wants to report a bug, a glitch, a layout or design problem, or a requested improvement; re-test an issue said to be fixed; give feedback on an early build; or asks whether a problem is already being tracked.
---

# QA intake

Turn a teammate's report into an issue that says exactly what they meant, rests on evidence, sits in its context, and
lets whoever takes it start investigating without redoing this work. Document; never diagnose or fix.

## At the start

- Which way the issue will post. **Script mode**, through `qa_post.py`, needs a connected folder for the token and a
  network that reaches `api.notion.com`. **Connector mode** (step 8) posts the same draft through the Notion connector
  and needs neither: use it when there is no connected folder, or when `api.notion.com` is refused and can't be allowed
  — on Claude's Free plan, which reaches package managers only, it can't. Both modes draft, check and preview alike,
  and post only on the reporter's yes. In connector mode skip the token below.
- The scripts `frames.py`, `trim.py` and `qa_post.py`: carry each one needed from the plugin's copy (`${CLAUDE_SKILL_DIR}/scripts/`) into this session,
  and check its SHA-256 against that copy before running it.
- The reporter's Notion personal access token, saved once in `notion-token.txt` in the connected folder. Where there is
  none, give them this block to paste into Terminal on their Mac, the connected folder's path filled in. It is set out
  one step to a line so they can follow what it does; with no `#` comments, which zsh would try to run:

  ```
  (
    set -e
    cd '<connected folder>'
    open https://www.notion.so/developers/tokens
    printf '\nPaste your Notion token and press Return (it will stay hidden): '
    read -rs T; echo
    if [[ $T == ntn_* ]]; then
      printf '%s' "$T" > notion-token.txt
      chmod 600 notion-token.txt
      echo 'Saved. Go back to Claude and say done.'
    else
      echo 'That does not look like a Notion token. Nothing was saved. Copy it again and run this again.'
    fi
  )
  ```

  In order: stop at the first failure; go to the folder; open Notion's token page; ask for the token without showing
  it; save it only if it looks like a Notion token, readable only by them. The parentheses run it apart from their
  shell, so the token is gone when it ends. They paste the whole block and press Return. On the token page they select
  **New token**, name it, give it the **Notion API** capability (and, if a workspace picker appears, the workspace with
  the QA tracker), leave the expiry at its default of 1 year, select **Create token** and copy it; then they paste it
  into Terminal — nothing appears as they paste — and press Return. No sharing step is needed. When they say it is
  done, check that it reaches the tracker without printing it; never ask for it in chat.
- Where they see no **New token**: guests and restricted members cannot make one, and in some workspaces only owners
  can. Ask them to ask a workspace owner to let them, and meanwhile carry on with everything that needs no token —
  steps 1 to 7, the draft kept for them to post later.
- When Notion answers `401` (`unauthorized`), the token has expired or been revoked: have them make a new one and run
  the command again; the new token replaces the old one in the file.

Where a step cannot be done here — a package that will not install, the tracker out of reach — carry on with the rest,
and the issue says what could not be done, and why (step 9).
When the session's network refuses `pypi.org` or `files.pythonhosted.org`, give them
https://claude.ai/new#settings/capabilities/allowed-websites to add it (Settings → Capabilities → Allowed websites;
on a Team or Enterprise plan, an owner may need to add it), then try again, in a new chat if it is still refused.
When it refuses `api.notion.com`, use connector mode; on a paid plan, mention once that adding `api.notion.com` there
would let later issues post by script.

## Which workflow

- **A new report:** steps 1 to 9.
- **A re-test of an issue said to be fixed:** steps 1 to 9, with *Re-test* below.
- **Feedback on an early build:** steps 1 to 9, filed in the standard's form for an early build.
- **"Is anyone already on this?":** steps 1 to 4; answer with what was found and what the evidence shows; file nothing
  unless asked.
- **A problem with this tool itself:** the plugin's *contributing* skill.

## Steps

Copy this checklist and tick each step as it is done:

- [ ] 1 Receive
- [ ] 2 Understand
- [ ] 3 Context
- [ ] 4 Evidence
- [ ] 5 Draft
- [ ] 6 Check
- [ ] 7 Confirm
- [ ] 8 Post
- [ ] 9 Report

1. **Receive.** Keep the reporter's words verbatim, their style included.
2. **Understand.** Whenever anything material had to be inferred — what the problem is, which screen, what was
   expected — state it back in plain words, each concern on its own. Their interpretations stay theirs. Ask few, plain
   questions, about what they saw, only for what nothing else can supply. The reporter sets the issue's direction: what
   should happen instead, and any change to make, come from them. Never add an expectation or a fix they did not give;
   where one would help the developer, ask them.
3. **Context.** Before drafting, read the tracker, the data source
   `collection://0a35c2d3-3887-8317-90bf-076cbd7fbd82`: its schema with `Notion:notion-fetch`; open issues and those
   awaiting verification, by symptom and screen, with `Notion:notion-search` and `Notion:notion-query-data-sources`; each
   candidate whole with `Notion:notion-fetch`. Note how far the context reached.
4. **Evidence.** First gather it: every source the report supplies or points to — a file, a screenshot or recording
   shared elsewhere, a Slack message or thread, an email, a log, a document — becomes part of the evidence, its content
   brought into this session and under `evidence/`. Read what a connected tool can read (a Slack link with a Slack
   connector, a Google document with Google Drive), and keep the content, not the link: a message or log as text, with
   its author, place and time; a file as the file. What nothing here can read, ask the reporter to attach or paste.
   Then examine every piece before writing. Name the state a screenshot shows before comparing it. For a
   recording in the connected folder or attached to the chat, after `pip install av pillow`: `python3 frames.py <recording> <sheet.png>
   --motions`, then `python3 frames.py <recording> <sheet.png> --step 0.1 --from <s> --to <e>` over the motions that
   matter; look at each sheet; cut a clip with `python3 trim.py <recording> <clip.mp4> --from <s> --to <e>` and read it
   back the same way. Mark each statement as shown, the reporter's, inferred or unverified. Where the evidence is thin,
   ask for one capture the reporter can make; where something cannot be examined or obtained here, say so.
5. **Draft.** Read the team's standard whole (`${CLAUDE_SKILL_DIR}/references/authoring-standard.md`), then draft to it, carrying the account: what was supplied, what
   was done, what each statement rests on, and what was left. Write the draft as `notion.json` in one folder, its
   evidence under `evidence/`, in the form `qa_post.py` posts and the properties in the standard's order:
   every gathered file in the body as a `video`, `image` or `file`, every copied message, email or log as a `quote`
   with its author, place and time, the source's link after it where it has one. From here on
   that file is the draft: change it in place; never write the post again.
6. **Check** the draft against the standard as read, first that no link or pointer stands in for evidence: every link
   `qa_post.py preview` lists as outside the tracker follows a copy of its content in the issue, or the issue says
   why that content is not there; the tracker's own checks run in `qa_post.py` at the post.
7. **Confirm.** Run `python3 qa_post.py preview <folder>`, its `NOTION_TOKEN` filled from `notion-token.txt`, and show
   its output to the reporter as printed, without retelling it. Where an existing issue may be the same, ask that first, in their terms. Then ask with your question
   card: **Post as shown**, or **Request changes**, their notes in its Other box; where no card appears, ask in plain
   words. On changes, edit `notion.json`, preview it again and ask again. Post only on their explicit yes.
8. **Post** the approved folder, unchanged since its preview; a failed re-test as a round of the original. In script
   mode: `python3 qa_post.py post <folder>`, its `NOTION_TOKEN` filled from `notion-token.txt`. In connector mode,
   only as follows, through `qa_post.py`'s files and nothing composed by hand:
   1. Fetch the data source with `Notion:notion-fetch` and save its result's text whole as `schema.txt`; run
      `python3 qa_post.py connector <folder> --schema schema.txt`. It stops on any property or option the tracker no
      longer lists: correct the draft, preview it again and ask again.
   2. For each text file `plan.json` lists under `attach`: `Notion:notion-create-attachment` with its content and
      filename; in `create-pages.json`'s content, replace its `{{attach n}}` marker with
      `<file source="<markdown_source>">caption</file>`.
   3. `Notion:notion-create-pages` with `create-pages.json`'s parent, properties and content, unchanged otherwise.
   4. For each file under `manual`: `Notion:notion-create-file-upload`, then
      `python3 qa_post.py upload <file> --url <upload_url> --auth <authorization header>`. On exit 0, place it directly
      under its "Evidence n" line with `Notion:notion-update-page` (`insert_content`, after that line):
      `<image|video|file|pdf source="<markdown_source>">caption</image|…>`, the tag matching the file. On exit 3 the
      session can't reach Notion's upload: give the reporter the page's link and the list — each file, and the line it
      goes directly under — to drag in, and wait for them.
   5. A round: `Notion:notion-update-page` sets the original's Status to `plan.json`'s `round.status`, and inserts at
      its start the line `QA Issues (n): <mention url="<round's page url>"/>`, with a divider (`---`) under it unless its
      first block is already such a line.
9. **Report** the read-back — `qa_post.py` exits 0 only when every read-back matches; in connector mode, fetch the
   posted page (and, for a round, the original) with `Notion:notion-fetch`, save each result's text whole, and run
   `python3 qa_post.py verify <folder> --page <page.txt> [--parent <original.txt>]`, again once the reporter has added
   any files — the posted page's link for the
   reporter to check, and what could not be established, and why. Then wait for the reporter.

## Re-test

Look first for the original issue's own symptom, at its steps and at the moment its evidence shows it, at the resolution
it was measured at. Keep its environment unless the reporter says otherwise. Say what passes and what fails.

## Never

Diagnose, or propose a fix or an expected behaviour the reporter did not give; change the tracker's structure, anyone
else's issue, or a status beyond the standard; post an issue through the Notion connector other than in connector
mode as step 8 sets out; leave a link or pointer to evidence in place of the evidence itself. Raise anything with
consequences instead.
