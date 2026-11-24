---
name: draft-release-notes
description: Draft customer-facing software release notes from a supplied list of changes. Use when asked to turn release changes into release notes or a customer-facing changelog.
---

# Draft release notes

1. Use the changes supplied by the user. Ask for the change list if it is missing.
2. Include user-visible changes and omit internal maintenance unless the user says it affects
   customers. Preserve the supplied facts and leave unspecified versions and dates out.
3. Start with the Markdown H2 heading `Release notes`. Add H3 sections named
   `Improvements`, `Fixes`, and `Breaking changes` in that order, including only sections with
   entries. Write one concise bullet per change. For breaking changes, include migration steps
   if the user supplied them.
4. Return the draft in chat.
