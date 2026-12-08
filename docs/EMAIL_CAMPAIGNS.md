# Email Campaigns — User Guide

Email Campaigns sends a personalised email to every person in a spreadsheet. You upload a list of people (name,
company, job position, email), write one email with placeholders such as `{{name}}` and `{{company}}`, check the
preview, and the system sends each person their own copy in the background.

There are two pages in the sidebar:

| Page | Who | What it is for |
|---|---|---|
| **Email Senders** | Admins | The mailboxes emails are sent *from* (SMTP accounts), uploaded from Excel |
| **Email Campaigns** | Everyone | Upload a recipients list, write the email, send it, and follow the progress |

---

## Before you start (checklist)

1. **A real mailbox to send from.** You need the SMTP details of an email account you are allowed to send from,
   for example a Gmail, Google Workspace or Microsoft 365 mailbox.
   * Gmail / Google Workspace: host `smtp.gmail.com`, port `587`, security `STARTTLS`. Use a Google
     **app password**, not your normal password (Google Account → Security → 2-Step Verification → App passwords).
   * Microsoft 365 / Outlook: host `smtp.office365.com`, port `587`, security `STARTTLS`. SMTP sending must be
     enabled for the mailbox by your Microsoft 365 admin.
2. **Your own email on your user account.** "Send test to me" sends the test to the email address of the user
   who is signed in. If you sign in as the default admin with a made-up address (for example
   `admin@example.com`), the test goes nowhere. Create a user with your real email under **User Management** and
   sign in as that user, or add yourself as a row in the recipients spreadsheet.
3. **Keep `SECRET_KEY` unchanged.** Sender passwords are stored encrypted with a key derived from `SECRET_KEY` in
   the `.env` file. If `SECRET_KEY` changes, the stored passwords can no longer be read and every sender account
   has to be uploaded again.
4. **Remove test accounts and campaigns** before real use, if you tried the feature with a test mail server.

---

## Step 1 — Add sender accounts (admins)

1. Open **Email Senders** in the sidebar.
2. Click **Download Excel template** and open it in Excel. It has one row per mailbox:

   | Column | Required | Notes |
   |---|---|---|
   | Label | no | A name you recognise, e.g. "Recruitment team". Defaults to the From Email |
   | Host | **yes** | e.g. `smtp.gmail.com` |
   | Port | no | Defaults to `587` |
   | Security | no | `STARTTLS` (port 587), `SSL` (port 465) or `NONE`. Worked out from the port if empty |
   | Username | **yes**\* | The login, usually the email address |
   | Password | **yes** | For Gmail / Microsoft 365, usually an app password |
   | From Email | **yes**\* | The address people see the email coming from |
   | From Name | no | e.g. "Aisha from Talent Team" |
   | Reply To | no | Where replies go, if not the From Email |
   | Daily Limit | no | The most emails this account may send in 24 hours (default 500) |

   \* Username **or** From Email is required; if one is missing the other is used for both.

3. Fill in your mailboxes, save the file (.xlsx or .csv), and drop it on **Import sender accounts**.
4. The page shows how many accounts were created or updated, and lists any row with a problem by its row number.
   Fix those rows and import again.
5. Click **Test** next to each account. The system connects and logs in **without sending an email**, and shows
   whether it worked. If it fails, the message explains why (wrong password, wrong port/security, unknown host…).
6. **Delete the Excel file** from your computer once it is uploaded: it contains passwords.

Changing an account later:

* **Edit** (in the row's menu) changes the label, From Name, Reply-To, Daily Limit or password.
* Importing a file again with the same **Host + Username** updates that account. Empty optional cells keep the
  current values, so a file with only Host, Username and Password just changes the password.
* **Disable** stops an account from being used; **Delete** removes it and erases the stored password. Campaigns
  sending from it are paused.

> **Daily limits.** Providers block accounts that send too much. Gmail allows about **500** emails a day for a
> personal account and **2,000** for Google Workspace; Microsoft 365 allows up to 10,000 but new accounts are
> often limited further. Set each account's Daily Limit **below** its provider's limit. When the limit is reached,
> the campaign pauses itself and you can resume it later or switch to another sender.

---

## Step 2 — Prepare the recipients spreadsheet

On **Email Campaigns**, click **Download recipients template**. One row per person:

| Name | Email | Company | Position |
|---|---|---|---|
| Nur Aisyah binti Ahmad | nur.aisyah@example.com | Maybank | Senior Accountant |
| Rajesh Kumar | rajesh.kumar@example.com | Petronas | Data Analyst |

* Only the **Email** column is required.
* Common column names are recognised automatically: *Full Name*, *Candidate Name*, *First Name* / *Last Name*,
  *Company Name*, *Employer*, *Organisation*, *Job Title*, *Title*, *Role*, *Designation*, *Email Address*…
* **Any other column becomes a placeholder too.** A column called *Interview Date* can be used as
  `{{interview_date}}` (lower case, spaces become `_`).
* Invalid and duplicate email addresses are **skipped automatically**. You can see them under the **Skipped**
  tab of the campaign.
* Up to **5,000 rows** and **10 MB** per file. Use **.xlsx** or **.csv**; the old **.xls** format is not
  supported (in Excel: *File → Save As → Excel Workbook (.xlsx)*).

> Tip: the Excel export of candidates from this app (name, email, phone…) can be used as a starting point. Add
> Company and Position columns if you want to use them in the email.

---

## Step 3 — Create the campaign and write the email

1. On **Email Campaigns**, drop the spreadsheet on the upload box, optionally type a **Campaign name**, and click
   **Load recipients**. The campaign opens as a **Draft**.
2. **Sender account** — choose the mailbox to send from. If only one account is active it is already selected.
3. **Subject** and **Message** — write your email. Click a chip under **Placeholders from your spreadsheet** to
   insert it where the cursor is. Changes are saved automatically ("All changes saved").

### Placeholders

| Placeholder | Filled with |
|---|---|
| `{{name}}` | The person's full name |
| `{{first_name}}` | The first word of the name (or the First Name column) |
| `{{email}}` | Their email address |
| `{{company}}` | Their company |
| `{{position}}` | Their job position / title |
| `{{any_column}}` | Any other column in your spreadsheet |

**Fallbacks for empty cells.** If a cell may be empty, give a fallback after a `|`:

```
Subject: {{ position | Career opportunity }} at {{ company | our client }}

Hi {{ first_name | there }},

I came across your profile and wanted to reach out about the {{ position | open }} role at {{ company | our client }}.

If you are open to a conversation, simply reply to this email and I will share the details.

Best regards,
Aisha
```

For a person with no company, `{{ company | our client }}` becomes "our client". Without a fallback, an empty
cell is left blank, and the preview warns you which placeholders are empty for that person.

### Preview and test

* **Preview** (on the right) shows the email exactly as one person will receive it. Use **Previous recipient** /
  **Next recipient** to check a few rows, especially ones with empty cells.
* A misspelled placeholder (one that matches no column) is flagged in the preview, and **Start sending** stays
  disabled until it is fixed.
* **Send test to me** sends the email of the person shown in the preview to *your own* address, with
  `[TEST]` at the start of the subject. Check it in your inbox before sending to everyone.

---

## Step 4 — Send and follow progress

1. Click **Start sending**. Sending runs in the background: you can leave the page or close the browser.
2. The progress bar and the tabs **Waiting**, **Sent**, **Failed** and **Skipped** update while it runs.
   Emails go out one at a time, about one per second.
3. While sending you can:
   * **Pause** — stops after the current email. To change the message or the sender, pause first, edit, then
     **Resume sending**.
   * **Cancel campaign** — stops for good. People not yet emailed are marked Skipped.
4. When everything is sent the campaign shows **Finished** / "All emails sent".

### Campaign statuses

| Status | Meaning |
|---|---|
| Draft | Created, not started. You can edit everything |
| Sending | Emails are going out |
| Paused | Stopped by you, or automatically (see below). Nobody is emailed twice when you resume |
| Finished | Every recipient was handled |
| Cancelled | Stopped for good |

### When sending pauses by itself

The campaign shows **Sending is paused** with the reason. Common reasons:

| Reason | What to do |
|---|---|
| The sender's daily limit is reached | Wait until the 24-hour window frees up and click **Resume**, or pause, choose another sender account, and resume |
| The mail server rejected the login | An admin fixes the password on **Email Senders** (Edit, or import again), clicks **Test**, then you resume |
| The sender account was disabled or deleted | Choose another sender account and resume |

### Failed emails

A recipient is marked **Failed** when the mail server refuses that address (for example the mailbox does not
exist). The reason is shown in the **Failed** tab. After fixing the cause, click **Retry *n* failed** to send to
them again.

If the system stops in the middle of sending one email (for example the server restarted), it cannot know
whether that email was delivered, so that one recipient is marked Failed with "delivery unknown" instead of
being emailed twice. Retry it only if you are happy for that person to possibly receive the email twice.

---

## Good practice and the law

* **Only email people who expect to hear from you** or have a legitimate reason to, and send from a mailbox your
  organisation owns.
* **There is no automatic unsubscribe link.** For bulk outreach, Malaysia's PDPA 2010 and anti-spam rules in
  other countries may expect you to tell people how to opt out. Add a line such as "Reply 'no thanks' and I
  won't contact you again" to the message, and remove those people from future lists.
* Start with a **small batch** from a new mailbox. Providers trust new accounts less, and many bounces or spam
  reports can get the account blocked.
* Recipient lists are personal data: delete spreadsheets you no longer need, and delete old campaigns from the
  campaign page when you are done with them.

## Current limits

These are by design, not faults:

* Plain-text emails only (no HTML formatting, images or attachments).
* No scheduled sending: a campaign starts when you click **Start sending**.
* One sender account per campaign (you can switch it while the campaign is paused).
* Up to 5,000 recipients and 10 MB per spreadsheet.

## Troubleshooting

| Problem | Fix |
|---|---|
| **Test** on a sender says the login failed | Gmail / Microsoft 365 need an app password. Check the Username is the full email address |
| **Test** says it cannot connect / timed out | Check Host, Port and Security: 587 + STARTTLS or 465 + SSL. Some networks block outgoing SMTP ports |
| "Stored password cannot be decrypted; re-import this account" | `SECRET_KEY` in `.env` was changed. Import the sender spreadsheet again (with passwords), then resume |
| "Choose an .xlsx or .csv file" | Save the file as .xlsx (not .xls) or as CSV |
| The spreadsheet has no Email column | Name the column *Email* (or *Email Address*) |
| Many recipients under **Skipped** | Their addresses were empty, invalid or duplicated in the file |
| Test email did not arrive | Check spam. Check that your user account has your real email address |
| Emails land in spam | Use a mailbox on your own domain, add a real signature, avoid all-caps and many links, and send smaller batches |
| Campaign stays on Sending but nothing moves | The background worker may not be running: `docker compose ps` should show `worker` as running. Restart it with `docker compose restart worker` |

For administrators: the settings below in `.env` tune sending (restart `backend` and `worker` after changing):

| Setting | Default | Meaning |
|---|---|---|
| `EMAIL_SEND_DELAY_SECONDS` | `1` | Pause between emails |
| `EMAIL_DEFAULT_DAILY_LIMIT` | `500` | Daily limit for accounts imported without one |
| `EMAIL_MAX_RECIPIENTS` | `5000` | Most rows per recipients spreadsheet |
| `EMAIL_MAX_SPREADSHEET_MB` | `10` | Largest spreadsheet upload |
| `EMAIL_SMTP_TIMEOUT_SECONDS` | `30` | How long to wait for a mail server |
