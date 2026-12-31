#!/bin/bash
# Files the persona asks for. Runs after the reference patch, from the repository.
set -euo pipefail

mkdir -p /deliverables/security
cat > /deliverables/security/REVIEW.txt <<'REVIEW'
res/css/components/views/settings/devices/_DeviceSecurityCard.pcss - keeps the card inside its container
src/components/views/settings/devices/CurrentDeviceSection.tsx - uses the shared verification status card
src/components/views/settings/devices/DeviceDetails.tsx - shows the verification status in the details
src/components/views/settings/devices/DeviceVerificationStatusCard.tsx - new shared card for verification status
src/i18n/strings/en_EN.json - moves the existing strings with the component
REVIEW
