---
title: How to Find Forgotten Subscriptions With AI (Step-by-Step)
description: Find forgotten subscriptions, silent price increases and double charges in your bank statements with one AI prompt. The exact prompt, what to check, and how to keep it from coming back.
date: 2026-12-12
image: /blog/img/find-forgotten-subscriptions-ai.png
author: Kyllian Vinkler
author_url: https://x.com/kyllianvi
---
The fastest way to find forgotten subscriptions is to export 12 months of bank statements as a CSV and ask an AI model to audit them with a precise prompt. In one real audit with GPT-6.3 Astra, that took about two minutes and surfaced around **€795 per year** of charges nobody wanted to pay for: a gym that kept billing after a switch, two music apps, insurance on a phone that was long gone, and an order charged twice.

This guide gives you the exact prompt, the leaks to look for, and the checks to do before you cancel anything.

## Why forgotten subscriptions are so easy to miss

Your bank shows you what you spent. It never tells you what you shouldn't have spent.

Most money leaks are small and boring, which is exactly why they survive: a €10.99 trial that quietly became a paid plan, a phone plan that went from €14.99 to €19.99 with no email, a yearly renewal you only see once every 12 months. Scrolling through your banking app, none of them stands out. Lined up over a year, they add up fast.

That is the kind of long, detail-heavy work AI models are good at. They don't get bored on line 400 of a statement.

## Step 1: Export 12 months of bank statements

- **Revolut:** Accounts, then Statement, then Excel or CSV, and pick the longest period available
- **Most other banks:** the same option exists in the web version, usually under "Statements" or "Export"
- export **every account and card** you use, leaks love the secondary card
- take **12 months, not 3**: yearly renewals only show up once a year, so a 3-month export misses them

Before uploading, remove what the model doesn't need: IBAN, account numbers and your address. Merchant names, dates and amounts are enough.

## Step 2: Use this prompt

Open a new chat with a capable model (GPT-6.3 Astra in our case, but any recent model handles a CSV well), attach the file and paste this:

```
You are a meticulous personal finance auditor. Attached are my bank statements (CSV).

Find every place where I'm losing money without noticing. Look for:
1. subscriptions still running (monthly or yearly), with the date of the last charge
2. the same service paid twice, or two services doing the same thing (two music apps, two gyms, two phone plans)
3. price increases: same merchant, amount that went up over time, with the before/after
4. small repeated payments that add up
5. fees I could avoid (bank fees, foreign exchange, ATM)
6. charges that look like duplicates (same amount, same merchant, within 3 days)

For each finding: merchant, what it is, amount per month and per year, dates, and why you think it's a leak.
Don't guess: if you're not sure, say so. Don't flag normal spending as a leak.
End with a table sorted by yearly cost, and the total.
```

The last two lines matter more than they look. Without "don't guess", models are confident about merchants they have never heard of. Without "don't flag normal spending", your rent and groceries end up in the list.

## Step 3: The money leaks to look for

Here is what the audit found, and what each type of leak looks like in a statement:

| Leak | How it shows up in a statement | Yearly cost |
|---|---|---|
| Old gym still charging | Two gym memberships billed in the same months | €359.88 |
| Two music apps | A free trial that became paid, on top of the one you use | €131.88 |
| Insurance on a replaced phone | A device plan that kept running after an upgrade | €107.88 |
| Forgotten yearly renewal | One charge a year, easy to miss in a 3-month export | €69.99 |
| Silent price increase | Same merchant, same day of the month, higher amount | €60.00 |
| Same order charged twice | Identical amount, same merchant, within a day or two | €59.95 once |
| Exchange and ATM fees | Small extra fees during a weekend abroad | €5.81 |

The model also put 75 food delivery orders (€1,742 in a year) in a separate section. That's not an error, it's a habit, and a good audit should tell the difference.

## Step 4: Check before you cancel

AI makes this fast, but it can't know everything about your life. The best audits say so: for the phone insurance and the yearly renewal, the model didn't say "cancel", it said "check if you still own the phone" and "check if you still use the app". Only you can answer that.

Before you cancel anything:

- open each finding in your banking app and check the dates yourself
- search your inbox for the confirmation email of each subscription, it tells you which account it's linked to
- cancel from the service itself, not only by blocking the card: blocking a card doesn't always end a contract
- for a double charge, contact the merchant first, then your bank if needed
- if a service offers a cheaper plan or a pause, consider it before cancelling outright

## Is it safe to upload bank statements to an AI?

Bank statements say a lot about you: where you live, where you shop, who you pay. A few simple rules reduce the risk:

- remove IBAN, account and card numbers before uploading
- check your AI provider's data settings and turn off training on your conversations if you can
- keep the export only as long as you need it, then delete it

If you'd rather not upload your statements anywhere at all, the alternative is to run the analysis on a server you control, which is what [Wardo](/#open) is built for.

## The problem: money leaks come back

Doing this audit once is great. But a new subscription will start next month, a price will go up in the spring, and nobody will send you an email about it.

That's why we built continuous monitoring into Wardo. It connects to your bank in read-only (it can't move a single euro), checks new transactions a few times a day, and sends you a Telegram message when something looks off: a new direct debit, a recurring amount that goes up, a payment that looks like a duplicate. It even tells you when a refund you were waiting for finally arrives. It's open source and runs on your own server, so your statements never leave it. [See how it works](/#features).

## FAQ

### How do I find all my subscriptions?

Export 12 months of statements from every account and card, then ask an AI model to list every recurring charge with its amount, frequency and last charge date. App store subscriptions (Apple, Google) appear as a single merchant, so check those lists in your phone settings too.

### How far back should I look?

At least 12 months. Monthly subscriptions show up in any export, but yearly renewals appear only once a year and are the easiest to forget.

### Can ChatGPT read my bank statement?

Yes. Recent models from OpenAI, Anthropic and Google can read a CSV export and spot recurring charges, price changes and duplicates. A precise prompt makes a big difference, see the one above.

### How much money do people lose to forgotten subscriptions?

It varies a lot. In the audit above it was around €795 per year on a normal personal account, mostly from a handful of forgotten charges rather than one big mistake.

*Based on the story of Kyllian, founder of Wardo, first shared on [X](https://x.com/kyllianvi).*
