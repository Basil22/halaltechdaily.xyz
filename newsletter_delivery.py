"""Provider selection for scheduled editions only; transactional mail stays on Resend."""
import re
import time
from functools import lru_cache

from config import (FROM_EMAIL, NEWSLETTER_EMAIL_PROVIDER, SES_REGION,
                    SES_CONFIGURATION_SET)


def result(outcome, code, message, *, message_id=None, stop=False):
    return dict(outcome=outcome, code=code, message=message,
                provider=NEWSLETTER_EMAIL_PROVIDER, provider_message_id=message_id,
                stop=stop)


@lru_cache(maxsize=1)
def ses_client():
    import boto3
    from botocore.config import Config
    return boto3.client('sesv2', region_name=SES_REGION,
                        config=Config(connect_timeout=3, read_timeout=10,
                                      retries={'total_max_attempts': 1}))


def send_newsletter(to, subject, html, *, headers, resend_sender):
    if NEWSLETTER_EMAIL_PROVIDER == 'resend':
        accepted = resend_sender(to, subject, html)
        return result('accepted' if accepted else 'failed',
                      'accepted' if accepted else 'resend_error',
                      'Accepted by email provider.' if accepted else 'Resend newsletter submission failed.')
    if NEWSLETTER_EMAIL_PROVIDER != 'ses':
        return result('failed', 'configuration_error', 'Unknown newsletter email provider.', stop=True)
    if not SES_CONFIGURATION_SET:
        return result('failed', 'configuration_error', 'SES_CONFIGURATION_SET is required for newsletter feedback.', stop=True)

    from botocore.exceptions import (BotoCoreError, ClientError, ConnectTimeoutError,
                                     EndpointConnectionError, NoCredentialsError,
                                     PartialCredentialsError)
    plain = re.sub(r'<[^>]+>', '', html)
    plain = re.sub(r'\n{3,}', '\n\n', plain).strip()
    try:
        client = ses_client()
        for attempt in range(3):
            try:
                response = client.send_email(
                    FromEmailAddress=f'Halal Tech Daily <{FROM_EMAIL}>',
                    Destination={'ToAddresses': [to]},
                    ConfigurationSetName=SES_CONFIGURATION_SET,
                    Content={'Simple': {
                        'Subject': {'Data': subject, 'Charset': 'UTF-8'},
                        'Body': {'Html': {'Data': html, 'Charset': 'UTF-8'},
                                 'Text': {'Data': plain, 'Charset': 'UTF-8'}},
                        'Headers': [{'Name': name, 'Value': value} for name, value in headers.items()],
                    }})
                message_id = response.get('MessageId')
                if not message_id:
                    return result('failed', 'delivery_unknown', 'SES returned no message ID; delivery is uncertain. Review before resending.', stop=True)
                return result('accepted', 'accepted', 'Accepted by SES.', message_id=message_id)
            except ClientError as exc:
                error = exc.response.get('Error', {})
                code = error.get('Code', '')
                # Inspect provider text to classify it, but never expose it in reports.
                message = str(error.get('Message', '')).lower()
                if 'daily' in message and any(word in message for word in ('quota', 'limit')):
                    return result('failed', 'daily_quota_exceeded', 'SES daily sending quota exhausted. Wait for capacity before restarting.', stop=True)
                if code in ('TooManyRequestsException', 'Throttling', 'ThrottlingException'):
                    if attempt < 2:
                        time.sleep(2 ** attempt)
                        continue
                    return result('failed', 'throttled', 'SES sending rate exceeded. Restart later at a lower rate.', stop=True)
                status = exc.response.get('ResponseMetadata', {}).get('HTTPStatusCode', 0)
                if status >= 500:
                    return result('failed', 'delivery_unknown', 'SES server error; delivery is uncertain. Review before resending.', stop=True)
                if 'not verified' in message or 'sandbox' in message:
                    return result('failed', 'identity_not_verified', 'SES identity or recipient is not verified. Check region and production access.', stop=True)
                if code in ('MessageRejected', 'MessageRejectedException', 'BadRequestException', 'InvalidParameterValue'):
                    return result('failed', 'message_rejected', 'SES rejected this message. Check recipient and message configuration.')
                return result('failed', 'ses_configuration_error', 'SES denied sending. Check permissions, identity, configuration set, and account sending status.', stop=True)
    except (NoCredentialsError, PartialCredentialsError):
        return result('failed', 'credentials_error', 'AWS credentials unavailable. Check the EC2 IAM role.', stop=True)
    except (EndpointConnectionError, ConnectTimeoutError):
        return result('failed', 'connection_error', 'Could not connect to SES. No automatic resend was attempted.', stop=True)
    except BotoCoreError:
        return result('failed', 'delivery_unknown', 'SES response unavailable; delivery is uncertain. Review before resending.', stop=True)
