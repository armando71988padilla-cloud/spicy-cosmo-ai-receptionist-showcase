# Spicy Cosmo RC1 Client Install Checklist

## Before Install
- confirm Ubuntu system is working
- confirm python3 is installed
- confirm Ollama is installed
- confirm Ollama is running on 127.0.0.1:11434
- confirm the RC1 bundle file exists
- confirm the business has final hours, services, and staff list ready

## Install Steps
- extract the verified RC1 bundle
- enter the extracted `spicy-cosmo-rc1` folder
- review `docs/README.md`
- review `docs/INSTALL.md`
- update `config/business_profile.json`
- update `config/barbers.json`
- run `./ops/reset_trial_state.sh`
- run `./citadel-spicy start`
- run `./citadel-spicy check`
- run `./citadel-spicy smoke`
- optional persistent setup: `./ops/install_spicy_bundle.sh`
- for Goodfellas live guest deployment, verify Cloudflare Tunnel routes for `example.com` and `api.example.com`

## Required Health Checks
- scheduler_http healthy on 8890
- spicy_cosmo_api healthy on 8892
- spicy_ollama_api healthy on 8893
- Ollama responds on 11434
- appointments.json starts empty
- shop_confirmation_requests.json starts empty

## Customer Acceptance Test
- place one normal typed booking
- place one voice-to-text booking from phone
- test one alternate-slot suggestion
- test one unsupported-service note capture
- test same-session cancel
- test same-session reschedule
- verify scheduler/admin view updates correctly on the private admin path

## Do Not Ship Until
- business name is correct
- phone number is correct
- address is correct
- hours are correct
- services and prices are correct
- staff names are correct
- regression returns FINAL_RESULT=PASS

## Final Delivery Items
- verified bundle file
- SHA256SUMS.txt
- README
- INSTALL
- release notes
- handoff
- demo script
- Goodfellas Cloudflare deployment notes

## RC1 Warning
This is a controlled-deployment packaged prototype, not a fully hardened SaaS platform yet.
