# STANDING RULES (public copy)

Terry Bryant's full rules, methods, playbooks, agent instructions and contact lists are CONFIDENTIAL TRADE SECRETS. They live in her private vault (Google Drive folder "TERRY – CONFIDENTIAL TRADE SECRETS"), not in this public repository. Before working here, ask Terry to share them with the session.

NEVER commit methods, playbooks, money strategy, agent instructions, client files or contact lists (Rolodex, media lists, news desks) to this repository: it is public. Keep them in the private vault.

Terry directs; Claude executes. Commit, merge to main, push, verify live.



## STORY PAGES (Jan 2 2027)

Every wire headline opens our own page first, at s/<slug>.html, then a button goes to the outlet. Written by scripts/story_pages.py on every wire run; never hand-edit s/, it is regenerated. Only the outlet's own feed teaser is shown, credited; never article text. Every page is noindex and in no sitemap or feed. To switch it off: STORY_PAGES = False at the top of scripts/story_pages.py, then push; the next run links cards straight out again and deletes s/.
