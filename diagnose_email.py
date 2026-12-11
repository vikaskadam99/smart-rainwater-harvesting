"""
diagnose_email.py
-----------------
CLI diagnostic tool to validate .env SMTP configuration, test SMTP handshake/login
without sending an email (--check), or send a real diagnostic test email to an
STC/college or personal address (--send-test <email>).
"""

import argparse
from config import Config
from auth.email_service import test_smtp_connection, send_email


def main():
    parser = argparse.ArgumentParser(description="Diagnose SMTP configuration & email delivery for Smart RWH System.")
    parser.add_argument("--check", action="store_true", help="Validate .env config and test SMTP handshake + login without sending.")
    parser.add_argument("--send-test", metavar="EMAIL", help="Send a real diagnostic test email to the specified recipient.")
    args = parser.parse_args()

    print("=== Smart RWH System SMTP Diagnostic ===")
    print(f"MAIL_SERVER         : {Config.MAIL_SERVER}")
    print(f"MAIL_PORT           : {Config.MAIL_PORT}")
    print(f"MAIL_USE_TLS        : {Config.MAIL_USE_TLS}")
    print(f"MAIL_USE_SSL        : {Config.MAIL_USE_SSL}")
    print(f"MAIL_DEFAULT_SENDER : {Config.MAIL_DEFAULT_SENDER or '(not set)'}")
    print(f"MAIL_SUPPRESS_SEND  : {Config.MAIL_SUPPRESS_SEND}")

    valid, issues = Config.validate_mail_config()
    if not valid:
        print("\n[CONFIG INVALID]")
        for issue in issues:
            print(f"  - {issue}")
        return

    print("\n[CONFIG OK] Testing SMTP connection & authentication...")
    conn_res = test_smtp_connection()
    print(f"Connection Success  : {conn_res['success']}")
    print(f"Error Code          : {conn_res['error_code']}")
    print(f"Details             : {conn_res['details']}")

    if args.send_test and conn_res["success"]:
        print(f"\nSending diagnostic test email to {args.send_test}...")
        res = send_email(
            to_email=args.send_test,
            subject="SMTP Diagnostic Test - Smart Rainwater Harvesting System",
            text_body="This is a diagnostic test email from Smart Rainwater Harvesting System (KLECET Chikodi).",
            event_type="diagnostic_test",
        )
        print(f"Send Success        : {res['success']}")
        print(f"Message-ID          : {res['message_id']}")
        print(f"Error Code          : {res['error_code']}")
        print(f"Provider Response   : {res['provider_response']}")


if __name__ == "__main__":
    main()
