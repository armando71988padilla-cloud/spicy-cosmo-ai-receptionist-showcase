# Config Template Notes

This folder is the reusable business-config starter pack for Spicy Cosmo RC1.

## Files
- `business_profile.template.json`
- `staff.template.json`

## How to Use
1. Copy the template file you want to real config files.
2. Replace placeholder values like `__BUSINESS_NAME__`.
3. Rename `staff.template.json` content key from `staff` to the business-specific meaning if needed in the future.
4. Keep IDs lowercase with underscores.
5. Keep hours in `HH:MM-HH:MM` or `closed`.

## Important RC1 Note
Current live code still expects:
- `config/business_profile.json`
- `config/barbers.json`
- key name: `barbers`

So this template pack is a packaging layer starter.
Do not wire the generic `staff` key into runtime until the runtime is updated to support it.

## Recommended First Vertical Mappings
- barber shop -> barbers
- salon -> stylists
- clinic -> providers
- dentist -> dentists
- law office -> attorneys

## Known RC1 Mismatch To Fix Later
If live booking is direct-confirmation for supported services, do not leave the confirmation policy saying all appointments are only requests.

