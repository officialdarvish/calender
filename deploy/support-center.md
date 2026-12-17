# Website Support Center

The support launcher appears on the public website in seven languages. Guests can
start a ticket without creating a site or Telegram account. Guest history is
limited to the same browser session; signed-in students have account history.
The support inbox is separate from signed student chat, booking and payments.

Open `/teacher/support/` on the teacher panel as owner. You can read, answer and
close requests even without Telegram. For the optional integration:

1. Create a dedicated bot in BotFather. Do not reuse the notification or backup
   bot. Open the bot in Telegram and send it `/start` from the account that will
   manage support.
2. Enter the bot token and your **private** Telegram chat ID in Support Center.
   Test checks the bot and private chat without sending a message. Then enable
   the Telegram relay and save. The bot must not have
   a webhook or another polling client. Do not publish the token.
3. On the next notification ticks, explicit text sent via the public support
   widget can be relayed to the private chat. Use Telegram's Reply action on
   the bot message to send a response back to the same website ticket.
   Inbox and Telegram are asynchronous, not a promise of immediate staff response.

The support message body and subject can be sent to a configured Telegram bot.
Structured contact data are kept in the owner panel, and no booking or payment
parameters are sent. The widget warns not to include credentials or payment
information. Do not paste sensitive data. Test before inviting students.

The owner can publish FAQs and support hours, and save private quick replies.
Widget controls are localized in seven languages; FAQ/hours support Persian and
English with English fallback. Optional PNG/JPEG/WebP screenshots are private,
re-encoded server-side (metadata is discarded), and not sent to Telegram.
Signed-in students can opt in to an email reminder for an unread reply using
their verified account address. The email contains no ticket text or attachments.
Guests receive replies inside the same browser, not at an unverified email.

The database and site media are in the data backup. For safety, the Telegram
support token is not archived; after restore, re-enter configuration intentionally
and check that the correct private chat and dedicated bot are selected. Do not
leave two live instances polling the same bot.
