---
description: Agent team — drop an idea or request from the owner into the private ops-repo inbox
argument-hint: "\"<your idea or request>\""
---

File the owner's request in the agent team's inbox. Do not build it.

1. Search open issues for a duplicate: `gh issue list --repo anand62002/bharat-intelligence-ops --state open --search "<key words>"`. If one exists, comment the request there and reply with its link.
2. Otherwise create one: `gh issue create --repo anand62002/bharat-intelligence-ops --title "<short title>" --label "type:request,status:new,role:owner" --body "<the request in the owner's words, then: what problem it solves, how we would know it worked, any files you know it touches (look them up)>"`.
3. Reply with the link and: "The PM will triage it at the Saturday board meeting (or run /board-weekly now)."

Request: $ARGUMENTS
