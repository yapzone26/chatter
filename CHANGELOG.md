# Chatter changelog

One line per change, newest last. Read this before changing the app.

- 2026-12-01: Earlier work (before this log): currency converter, gold/silver, live scores, WhatsApp share, translate, saved posts, bolder text, dark mode, red like heart, trusted sites per topic, always-alive For You feed, install banner, share previews, More menu. Leaders tab, polls and trade tickets removed on Raihan's request — do not bring back.
- 2026-12-01: Pull-to-refresh on phones: pull down at the top of any tab to reload posts, headlines, scores and rates (also stops the browser's own full-page reload on pull).
- 2026-12-01: "New posts" pill: when someone posts while you are scrolled down the feed, a blue "↑ 1 new post" button appears at the top; tap it to jump up (hides itself when you reach the top).
- 2026-12-01: Skeleton loading placeholders: grey shimmering post and headline shapes show while the feed, headlines and search news load, instead of blank space or "Loading…" text (respects reduce-motion; footer v18).
- 2026-12-01: (Checked, already in place before this log: photos in posts lazy-load, and photos are shrunk to max 1600px JPEG before upload. No change needed.)
- 2026-12-01: Search history: your last 8 searches show as "Recent searches" chips on the Search tab (saved only on your device, with a Clear button); footer v19.
- 2026-12-01: Profile bio and link: on your own profile tap "Edit bio" to add a short bio (160 letters) and one website link; others see it on your profile (links open safely in a new tab). Database: added optional profiles.bio and profiles.link columns, users can only edit their own; footer v20.
- 2026-12-01: Follow suggestions: the Following tab now shows a "Who to follow" box with up to 5 people who posted most (and got the most likes) in the last 30 days that you do not follow yet, each with a one-tap Follow button; no database change; footer v21.
- 2026-12-01: Hashtag pages: tapping a #tag or $TICKER now opens a page header showing the tag, how many posts and people use it (and how many this week), with Share (link like …/chatter/#tag=%23cricket opens straight to that tag) and Close buttons; no database change; footer v22.
