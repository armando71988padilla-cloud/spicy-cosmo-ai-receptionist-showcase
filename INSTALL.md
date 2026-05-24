# Spicy Cosmo RC1 Install / Demo Notes

## Environment
Expected working environment:
- Ubuntu
- Python 3
- local Ollama installed and running
- project located at:
  - $HOME/citadel-ai/experiments/spicy-cosmo-ai

## Required Running Pieces
The following services should be available:
- scheduler HTTP on 127.0.0.1:8890
- private admin UI on 0.0.0.0:8891
- receptionist API on 127.0.0.1:8892 for tunnel-origin use
- Ollama bridge on 127.0.0.1:8893
- public guest UI on 127.0.0.1:8894 for Cloudflare Tunnel origin use
- Ollama on 127.0.0.1:11434

## Preflight
From project root run:

    ./ops/reset_trial_state.sh
    ./citadel-spicy check

Expected:
- appointments count = 0
- request count = 0
- health endpoints report OK

## Preferred Stack Control
Use the wrapper commands instead of manual process restarts:

    ./citadel-spicy start
    ./citadel-spicy check
    ./citadel-spicy restart
    ./citadel-spicy smoke

## Customer Demo Examples
These should work in RC1:
- Book me a Classic Haircut with Ryan on 2026-03-21 at 10:00. My name is Sam Carter and my phone is 361-555-2201.
- I want a Classic Haircut with Ryan on 2026-03-21 at 10:50. My name is Jordan Vale and my phone is 361-555-2202.
- that one
- I want a straight razor shave and a Classic Haircut with Ryan on 2026-03-21 at 12:00. My name is Rico Lane and my phone is 361-555-2203.
- yes
- cancel it
- move it to 4pm
- Yo, I’m trying to get cleaned up next Wednesday afternoon, probably like 2ish, classic cut, Ryan if he’s open. I’m Nina Torres, 361-555-2210.

## Regression Test
Run:

    ./citadel-spicy smoke

Passing result:
- SAFE_REGRESSION_SMOKE_OK

## Data Files
Live mutable data:
- data/appointments.json
- data/shop_confirmation_requests.json

Reset source:
- $HOME/citadel-ai/releases/spicy-cosmo-golden-baseline-20260314_170753

## RC1 Warnings
- same-session protection exists for cancel/reschedule
- quota cap is per chat session
- unsupported services are not auto-booked
- this is a controlled-demo build, not final production hardening

## Packaging Direction
Next packaging layers:
1. reusable business config template
2. launcher scripts
3. service and unit wrappers
4. exportable install bundle


## Goodfellas Live Public Guest Notes
Current live deployment shape:
- `example.com` publishes the guest booking UI only
- `api.example.com` publishes the guest chat API only
- both public hostnames are routed through Cloudflare Tunnel
- admin scheduler remains private and is not published on `example.com`

Important:
- `ui_public/index.html` is Goodfellas-specific right now because it targets `https://api.example.com`
- this public guest profile should be treated as a live deployment profile, not the reusable generic client export template
