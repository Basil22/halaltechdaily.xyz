#!/usr/bin/env python3
"""Read-only SES checks. Only --send-test explicitly sends one message."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from config import FROM_EMAIL, SES_REGION, SES_CONFIGURATION_SET, NEWSLETTER_EMAIL_PROVIDER
from newsletter_delivery import ses_client, send_newsletter


def inspect(client, domain, configuration_set):
    account = client.get_account()
    identity = client.get_email_identity(EmailIdentity=domain)
    destinations = client.get_configuration_set_event_destinations(ConfigurationSetName=configuration_set)
    events = set()
    for destination in destinations.get('EventDestinations', []):
        if destination.get('Enabled') and destination.get('SnsDestination', {}).get('TopicArn'):
            events.update(destination.get('MatchingEventTypes', []))
    mail_from = identity.get('MailFromAttributes', {})
    checks = {
        'Production access': bool(account.get('ProductionAccessEnabled')),
        'Sending enabled': bool(account.get('SendingEnabled')),
        'Domain verified': bool(identity.get('VerifiedForSendingStatus')),
        'DKIM successful': identity.get('DkimAttributes', {}).get('Status') == 'SUCCESS',
        'Custom MAIL FROM successful (if configured)': not mail_from.get('MailFromDomain') or mail_from.get('MailFromDomainStatus') == 'SUCCESS',
        'Bounce and complaint suppression enabled': {'BOUNCE', 'COMPLAINT'} <= set(account.get('SuppressionAttributes', {}).get('SuppressedReasons', [])),
        'Enabled SNS bounce and complaint destination': {'BOUNCE', 'COMPLAINT'} <= events,
    }
    quota = account.get('SendQuota', {})
    maximum = quota.get('Max24HourSend', 0)
    checks['Daily quota available'] = maximum == -1 or quota.get('SentLast24Hours', 0) < maximum
    checks['Sending rate available'] = quota.get('MaxSendRate', 0) > 0
    return checks, quota


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--send-test', metavar='EMAIL', help='Explicitly send one SES test after all checks pass.')
    args = parser.parse_args(argv)
    if not SES_CONFIGURATION_SET:
        print('FAIL: Set SES_CONFIGURATION_SET before running preflight.')
        return 1
    print(f'SES region: {SES_REGION}; newsletter provider: {NEWSLETTER_EMAIL_PROVIDER}')
    try:
        checks, quota = inspect(ses_client(), FROM_EMAIL.rsplit('@', 1)[-1], SES_CONFIGURATION_SET)
        for label, passed in checks.items():
            print(f'{"PASS" if passed else "FAIL"}: {label}')
        print(f'Quota: {quota.get("SentLast24Hours", 0)} used / {quota.get("Max24HourSend", 0)} per 24 hours; '
              f'{quota.get("MaxSendRate", 0)} recipients/second.')
        print('Also confirm the SNS email subscription and verify DMARC on a fresh received message.')
        if not all(checks.values()):
            return 1
        if args.send_test:
            if NEWSLETTER_EMAIL_PROVIDER != 'ses':
                print('FAIL: Explicit test requires NEWSLETTER_EMAIL_PROVIDER=ses for this command.')
                return 1
            delivery = send_newsletter(args.send_test, 'Halal Tech Daily — SES integration test',
                                       '<p>This test was sent by the newsletter SES integration.</p>',
                                       headers={}, resend_sender=None)
            print(delivery['message'])
            if delivery.get('provider_message_id'):
                print('SES message ID:', delivery['provider_message_id'])
            return 0 if delivery['outcome'] == 'accepted' else 1
        return 0
    except Exception:
        # AWS exceptions may include account identifiers or provider-supplied content.
        print('FAIL: AWS check failed. Check EC2 role credentials, SES permissions, region, and configuration-set name.')
        return 1


if __name__ == '__main__':
    sys.exit(main())
