# Draft: AI provider disclosure (terms / DPA)

**Status: DRAFT for legal review. Not legal advice. Do not publish before review.**

This draft covers what the product team knows about how ITC Copilot uses a third-party AI
provider. Legal counsel must review it, fill the bracketed items, and align it with the
provider's current terms and the customer agreement.

---

## Text for the terms of service / data processing agreement

**Use of a third-party AI provider.** When the customer switches on AI explanations, ITC
Copilot sends limited invoice information to [Groq, Inc.] ("AI Provider") to generate
plain-language explanations of reconciliation differences and drafts of supplier reminders.

**Data sent.** For each invoice that needs review: supplier name and GSTIN, the customer's
GSTIN, invoice and note numbers, invoice dates, taxable values and tax amounts, and flags
from the GST portal (such as reverse charge and ITC availability). For reminders, also the
customer's business name. ITC Copilot does **not** send uploaded files, bank details,
addresses, item descriptions, or personal data of the customer's users.

**Purpose and limits.** The information is sent only to produce the explanation or draft
requested by the customer. The AI Provider does not take decisions: suggested actions come
from fixed rules in ITC Copilot, every number in the AI's text is checked against the
customer's data, and the customer makes every decision.

**Retention by the AI Provider.** [To be confirmed from the AI Provider's current terms:
whether inputs and outputs are retained, for how long, whether they are used for training,
and whether a zero-retention option applies to our account.]

**Location.** Processing by the AI Provider may take place outside India, in [regions to be
confirmed]. [Confirm whether this is acceptable for each customer's data-residency needs.]

**Switching off.** The customer can run ITC Copilot with AI switched off; rule-based
explanations are then used and no invoice information is sent to the AI Provider.

**Sub-processor.** The AI Provider is listed as a sub-processor [in Annex X], with notice of
changes [N] days in advance.

---

## In-app wording (already shown under Settings > "How AI is used")

> When AI explanations are switched on, the facts of each row that needs review are sent to
> a third-party AI provider (Groq) to write a plain-English explanation and to draft supplier
> reminders: supplier names and GSTINs, invoice numbers, dates, amounts and the portal's
> flags. Your files, bank details, addresses and user details are never sent.

## Open questions for legal

1. Groq's data-retention and training terms for our plan; zero-retention availability.
2. Whether GSTINs and trade names of the customer's suppliers count as personal data for
   sole proprietors (a GSTIN can identify an individual), and the consequences under the
   Digital Personal Data Protection Act, 2023.
3. Cross-border transfer wording.
4. Customer consent: per organisation (an admin switch) or per user.
