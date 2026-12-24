"""Print emails from a mailbox in readable form.

Usage: python scripts/show_emails.py data/synthetic/alice.mbox "Q4 budget"
(the second argument is optional and matches part of the subject)
"""
import mailbox
import sys
from email import policy
from email.parser import BytesParser

path = sys.argv[1]
search = sys.argv[2].lower() if len(sys.argv) > 2 else ""
box = mailbox.mbox(path, factory=lambda f: BytesParser(policy=policy.default).parse(f))
for message in box:
    if search in message["Subject"].lower():
        print(f"From:    {message['From']}")
        print(f"Date:    {message['Date']}")
        print(f"Subject: {message['Subject']}")
        attachments = [part.get_filename() for part in message.iter_attachments()]
        if attachments:
            print(f"Attached: {', '.join(attachments)}")
        print()
        print(message.get_body(preferencelist=("plain",)).get_content())
        print("-" * 60)
