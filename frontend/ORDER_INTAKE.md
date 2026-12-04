# Order intake integration

The New Order form owns draft editing and saving. The intake adapter supplies an optional review proposal through the contract in `src/types/orderIntake.ts`. It returns an explicit disconnected state today.

A future authenticated backend integration can connect this flow:

1. Receive a permitted customer email on the server and deduplicate delivery using the mailbox and message identifiers.
2. Classify the message and extract only the details it contains. Scope catalogue matching and any proposed order to the coordinator's SHG. Leave uncertain fields unset and return questions for review.
3. Store a review proposal linked to its source. Notify the coordinator after that proposal is saved, with a link to review it. Keep mailbox and AI credentials on the server.
4. Return the reviewed proposal through the intake adapter. The form validates catalogue identifiers, preserves manual fields, and still requires the coordinator to save a draft and go through the existing confirmation flow.

The current draft contract has no special-instructions field. The intake review can display those instructions. Saving them requires an explicit backend contract change.
