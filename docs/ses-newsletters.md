# SES for scheduled newsletters

Scheduled subscriber editions can use SES. Signup confirmations, bulk confirmation
resends, preference links, re-engagement emails, samples and preview scripts continue
to use Resend. There is no automatic provider fallback or alternate signup flow.
All existing subscriber cadence and region settings still apply.

## AWS setup (us-east-1)

1. Verify `halaltechdaily.xyz`, Easy DKIM, and the existing custom MAIL FROM domain.
   Keep exactly one valid DMARC record. Confirm a fresh test passes DMARC after DNS
   caches expire. Obtain SES production access before cutover.
2. Keep SES on à-la-carte billing without dedicated IPs or optional paid analytics.
3. In SES, enable account-level suppression for both **bounces and complaints**.
4. Create a configuration set named `halaltechdaily-newsletters`. Create an enabled
   event destination for **Send, Delivery, Bounce, Complaint, Reject**, using a
   **Standard SNS topic** named `halaltechdaily-newsletter-feedback` in us-east-1.
5. Subscribe a monitored administrator email address to the SNS topic and **confirm
   the subscription using the link in the email**. The application does not consume
   feedback automatically in this release. Review complaints, hard bounces and
   rejections; SES suppression blocks future delivery to suppressed destinations.
   SES can accept a send request for a suppressed address without delivering it,
   so acceptance counts are not delivery counts. Do not clear suppressions merely
   to retry a campaign. SNS notifications have separate AWS usage pricing.
6. Restrict the SNS topic's `sns:Publish` grant to service principal
   `ses.amazonaws.com`, your AWS account (`AWS:SourceAccount`) and this configuration
   set ARN (`AWS:SourceArn`). Use the AWS console's generated policy and verify
   these restrictions before saving.

Reference: [SES SNS destinations](https://docs.aws.amazon.com/ses/latest/dg/event-publishing-add-event-destination-sns.html).

## Give EC2 permission

Inspect the instance's existing IAM role first. Add a dedicated policy to that
role; do not replace its existing permissions. If it has no role, create a role
trusted by `ec2.amazonaws.com`, then attach it using **EC2 → Instances → Actions →
Security → Modify IAM role**. No access key or SMTP password is needed.

Replace `ACCOUNT_ID` with the verified account ID in this policy:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "SendNewsletter",
      "Effect": "Allow",
      "Action": "ses:SendEmail",
      "Resource": [
        "arn:aws:ses:us-east-1:ACCOUNT_ID:identity/halaltechdaily.xyz",
        "arn:aws:ses:us-east-1:ACCOUNT_ID:configuration-set/halaltechdaily-newsletters"
      ],
      "Condition": {
        "StringEquals": {"ses:FromAddress": "newsletter@halaltechdaily.xyz"}
      }
    },
    {
      "Sid": "ReadNewsletterIdentity",
      "Effect": "Allow",
      "Action": "ses:GetEmailIdentity",
      "Resource": "arn:aws:ses:us-east-1:ACCOUNT_ID:identity/halaltechdaily.xyz"
    },
    {
      "Sid": "ReadNewsletterFeedbackConfiguration",
      "Effect": "Allow",
      "Action": "ses:GetConfigurationSetEventDestinations",
      "Resource": "arn:aws:ses:us-east-1:ACCOUNT_ID:configuration-set/halaltechdaily-newsletters"
    },
    {
      "Sid": "ReadSendingAccount",
      "Effect": "Allow",
      "Action": "ses:GetAccount",
      "Resource": "*"
    }
  ]
}
```

Use the instance role through boto3's credential chain. Check for obsolete
`AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, or local AWS profiles overriding that
role; do not print their values. The SES HTTPS API needs outbound HTTPS, not port 25.

## Configuration and read-only preflight

Retain `RESEND_API_KEY`. Set these in the application's existing `.env`:

```dotenv
NEWSLETTER_EMAIL_PROVIDER=resend
SES_REGION=us-east-1
SES_CONFIGURATION_SET=halaltechdaily-newsletters
```

Install requirements in the Python environment used by the service and scheduled
runner. Run from `/home/ec2-user/newsletter` with that same interpreter:

```bash
python3 tools/ses_preflight.py
```

This reads SES state and never sends. It checks domain authentication, production
access, suppression, enabled feedback destinations, and available quotas. It does
not verify email subscription confirmation, IAM SendEmail authorization, or inbox
placement; the explicit test below completes those checks.

After all checks pass, send **one explicitly authorized test** through the new
integration, without changing the saved provider setting:

```bash
NEWSLETTER_EMAIL_PROVIDER=ses python3 tools/ses_preflight.py --send-test YOUR_TEST_INBOX
```

Check its arrival, SPF/DKIM/DMARC, and SNS delivery notification. Send separately
authorized integration tests to SES simulator bounce and complaint addresses to
verify feedback notifications. No automated test suite sends real email.

## Approved cutover and rollback

Deployment requires separate user approval. Pause newsletter schedules and wait
for active newsletter processes to finish. Back up the database and previous code.
First follow the repository's staging workflow on port 8081 with a separate
database, verify with controlled recipients, obtain Basil's approval, and merge
the reviewed PR. Do not run a subscriber-wide job from staging.
Install the tested release and requirements. Apply the additive tracking migration
with the service interpreter:

```bash
python3 -c 'from db import init_newsletter_sends_table; init_newsletter_sends_table()'
```

Complete preflight and the integration tests. Change only
`NEWSLETTER_EMAIL_PROVIDER=ses`, then validate a small scheduled edition before
resuming all schedules. The normal pipeline observes subscriber cadence and keeps
region tracking; do not delete `.sent_today.json` to force a retry.

SES submissions run at most once per second per worker. Its throttling responses
are retried up to three submissions with bounded backoff; SDK automatic retries
are disabled. Quota exhaustion, permissions/configuration failures, and uncertain
delivery stop the run. Account quotas are shared across workers; if several region
jobs run concurrently, serialize them or request enough quota before cutover.

The send tracking migration adds provider, message ID and outcome code fields.
Each recipient/edition is reserved before HTTP. Accepted sends and uncertain or
interrupted submissions are held on subsequent runs. A daily quota error leaves
unattempted recipients eligible when capacity returns. Explicitly rejected sends
may be attempted on a later manual run. The script does not auto-resume campaigns.
Old records remain readable and existing sent records prevent repeat sends.

For uncertainty, inspect `newsletter_sends.provider_code` (`delivery_unknown` or
`submitting`) and SNS feedback before authorizing a resend. Do not blindly clear
holds. A confirmed SES event can resolve delivery operationally; this release does
not automatically reconcile it into the database.

For provider rollback, pause schedules and explicitly select
`NEWSLETTER_EMAIL_PROVIDER=resend` while keeping this release's send tracking.
Preserve the database and holds: switching providers does not replay uncertain
messages. A code rollback to the old release also removes these replay checks;
do not resume its schedules until accepted and uncertain recipients have been
reconciled. Keep the tracking migration; it is additive. Do not revoke Resend
credentials.
