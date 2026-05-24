# Spicy Cosmo RC1 Release Notes

## Release
- Name: Spicy Cosmo RC1
- Bundle: <LOCAL_RELEASE_BUNDLE_PATH>
- SHA256: 9cc5ed65c07ae8848bc0ca83b125358dc7c6eeb7ed21449f6fc21bd8132152f1

## Included
- receptionist chat API
- scheduler HTTP/API
- customer UI
- scheduler/admin UI
- portable baseline
- launcher scripts
- install script
- systemd user unit support
- config templates

## Verified RC1 Behaviors
- supported booking
- alternate-slot suggestions
- mixed unsupported + supported flow
- same-session cancel with confirmation
- same-session reschedule with confirmation
- same-session quota cap
- natural phrasing like next Wednesday, 2ish, and curly apostrophe names

## Verified Packaging
- portable export works
- portable bundle runs outside source tree
- regression passes in portable bundle
- install script rewrites systemd units to actual install path

## Verified UI Polish
- Goodfellas branded customer chat
- Goodfellas branded scheduler/admin console
- centered footer polish
- live status indicators
- action toasts, busy states, quick prompts, and stat cards

## RC1 Limits
- runtime still expects config/barbers.json and key name barbers
- unsupported services are captured for manual follow-up, not auto-booked
- this is a controlled-demo packaged prototype, not final hardened SaaS

## Rule
No runtime refactors before packaging notes, demo assets, and handoff are complete.


## Verified Live Goodfellas Deployment
- `example.com` serves the public guest booking UI over HTTPS
- `api.example.com` serves the guest API over HTTPS
- guest voice-to-text booking is verified working on phone
- `scheduler_view.html` is not exposed on the public guest hostname
- current public guest profile is Goodfellas-specific and not yet folded into the generic reusable bundle
