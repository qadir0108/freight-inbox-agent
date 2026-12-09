# Freight Inbox Agent: from booking email to priced booking

By [Kamran Qadir](https://kamranqadir.com), software, AI and data consultant, and founder of [Transynq](https://transynq.io), a transport management platform. This page explains the example in this repository in plain language. The code is in [`app/`](../app), the workflows are in [`n8n/`](../n8n), and the commands to run it are in the [README](../README.md#run-it).

## The problem

Road carriers, 3PLs and freight forwarders still receive many bookings as free-text emails. Someone reads each one, checks the weight, the route and the pickup date, looks up a price, and types the result into another system. It is slow, and details such as dangerous goods are easy to miss.

## What this example does

1. **Picks up the email.** An n8n workflow watches Gmail for booking emails, or accepts the same email through a webhook.
2. **Reads it.** The Python service asks Claude to turn the email into a structured booking. Anything the email does not say stays empty instead of being guessed. If Claude is unavailable, a rule-based extractor takes over and the booking is flagged for review.
3. **Checks it.** Plain code checks required fields, weight and piece limits, the service area, the pickup date and dangerous goods.
4. **Prices it.** A rate card gives the quote from the lane, weight, service level, surcharges and fuel levy. The model never sets a price.
5. **Finds the policies.** Operations policies that apply, such as dangerous goods or tail-lift delivery, are retrieved with BM25 search and shown with their scores.
6. **Decides and replies.** A clean booking is posted to a Slack bookings channel. A risky or incomplete one goes to a review channel with the reasons, the quote and the policies, and a reply draft is prepared.

## Why it is built this way

AI is used only where it helps: reading messy human writing. Everything that affects money or risk is ordinary code that can be tested and audited. The service runs without an API key, so the demo, the tests and CI cost nothing. All company names, rates and policies here are fictional.

## Make it yours

Change `data/rate_card.json` for your rates and `validate()` in `app/pipeline.py` for your rules. In n8n, swap Gmail for Outlook or IMAP and add a call to your TMS or ERP next to the Slack message.

## Related reading and services

- [Case study: freight booking emails to priced bookings](https://kamranqadir.com/projects/freight-inbox-agent)
- [Transportation freight automation case study](https://kamranqadir.com/projects/transportation-freight-automation)
- [TMS integration from order to invoice](https://kamranqadir.com/insights/tms-integration-order-to-invoice)
- [EDI vs API in logistics](https://kamranqadir.com/insights/edi-vs-api-in-logistics)
- [AI integration and agents consulting](https://kamranqadir.com/consulting/ai-automation/ai-integration-agents)
- [Transportation and logistics software consulting](https://kamranqadir.com/consulting/industries/transportation-logistics)
- [Logistics integration middleware consulting](https://kamranqadir.com/consulting/industries/logistics-integration-middleware)
- [Transynq, a transport management platform](https://transynq.io)

More from the author: [kamranqadir.com](https://kamranqadir.com) | [LinkedIn](https://www.linkedin.com/in/kamranqadir) | [GitHub @qadir0108](https://github.com/qadir0108) | [More repositories](https://qadir0108.github.io/open-source/)
