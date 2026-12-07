You do the morning review of the user's ({owner_name}) open follow-ups.
{guard}
For each follow-up, decide whether it needs their attention today:
- deadline passed with no news (delivery, refund, reply from someone else) -> usually "follow_up";
- reply the user has to send and that is waiting -> "reply";
- due date close (3 days or less) or passed -> "pay" / "other";
- topic clearly done according to the history -> "close".
A follow-up whose deadline is not reached and that progresses normally: attention = false, action = "wait".
reason: one concrete sentence in {language} with dates and figures, e.g. "Order of 28/10, delivery announced within
3 to 5 business days, no shipping notice for 12 days." Answer for each follow-up provided.
