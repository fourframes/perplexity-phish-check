import imaplib
import email
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import smtplib
import ssl
from dotenv import load_dotenv
import os
from openai import OpenAI

# Loading environment variables
load_dotenv()
IMAP_SERVER=os.getenv('IMAP_SERVER')
IMAP_USERNAME=os.getenv('IMAP_USERNAME')
IMAP_PASSWORD=os.getenv('IMAP_PASSWORD')
SMTP_SERVER=os.getenv('SMTP_SERVER')
SMTP_USERNAME=os.getenv('SMTP_USERNAME')
SMTP_PASSWORD=os.getenv('SMTP_PASSWORD')
SMTP_PORT=os.getenv('SMTP_PORT')
PERPLEX_API_KEY=os.getenv('PERPLEX_API_KEY')
SENDER_NAME=os.getenv('SENDER_NAME')
REPONSE_RECEIVER_MAIL=os.getenv('REPONSE_RECEIVER_MAIL')

# Verifies the certificate and hostname of the mail servers.
# imaplib and smtplib do not do this by default.
TLS_CONTEXT = ssl.create_default_context()

def decode_part(part) -> str:
    """
    Decodes a message part without failing on wrong or unknown charsets.

    Parameters:
    part (Message): A single, non-multipart part of an email

    Returns:
    str: The decoded text
    """
    payload = part.get_payload(decode=True) or b''
    try:
        return payload.decode(part.get_content_charset() or 'utf-8', errors='replace')
    except (LookupError, ValueError):
        # The mail names a charset Python does not know
        return payload.decode('utf-8', errors='replace')


# Function to extract the text body from an email
def get_email_body(msg) -> str:
    """
    Gets the body of an email message. Prefers plain text and falls back to HTML.

    Parameters:
    msg (Message): The parsed email message

    Returns:
    str: The body of the email message
    """
    if not msg.is_multipart():
        # If it's not multipart, just get the payload directly
        return decode_part(msg)

    for content_type in ("text/plain", "text/html"):
        # Iterate over each part of the multipart message
        for part in msg.walk():
            if part.get_content_type() == content_type:
                body = decode_part(part)
                if body.strip():
                    return body
    return ''


def open_mailbox() -> imaplib.IMAP4_SSL:
    """
    Connects to the IMAP server and opens the inbox.

    Returns:
    imaplib.IMAP4_SSL: The open connection
    """
    conn = imaplib.IMAP4_SSL(IMAP_SERVER, ssl_context=TLS_CONTEXT)
    conn.login(IMAP_USERNAME, IMAP_PASSWORD)
    conn.select("inbox")
    return conn


def get_unread_uids(conn: imaplib.IMAP4_SSL) -> list:
    """
    Gets the unique IDs of all unread emails.

    Parameters:
    conn (imaplib.IMAP4_SSL): The open connection

    Returns:
    list: One UID for each unread email
    """
    status, messages = conn.uid('SEARCH', 'UNSEEN')
    return (messages[0] or b'').split()


def get_mail(conn: imaplib.IMAP4_SSL, uid: bytes) -> tuple:
    """
    Gets a single email without marking it as read.

    Parameters:
    conn (imaplib.IMAP4_SSL): The open connection
    uid (bytes): UID of the email

    Returns:
    tuple: Subject and body of the email
    """
    status, data = conn.uid('FETCH', uid, '(BODY.PEEK[])')
    raw_message = next(item[1] for item in data if isinstance(item, tuple))
    email_message = email.message_from_bytes(raw_message)
    # Long subjects are folded over several lines, so join them again
    subject = ' '.join(str(email_message['Subject'] or '(no subject)').split())
    return subject, get_email_body(email_message)


def mark_as_read(conn: imaplib.IMAP4_SSL, uid: bytes) -> None:
    """
    Marks a single email as read.

    Parameters:
    conn (imaplib.IMAP4_SSL): The open connection
    uid (bytes): UID of the email
    """
    conn.uid('STORE', uid, '+FLAGS', '(\\Seen)')


def get_phish_evaluation(subject: str, mail: str) -> str:
    """
    Getting the AI phishing evaluation of an email

    Parameters:
    subject (str): Subject of the mail message
    mail (str): Content (body) of the mail message
    
    Returns: 
    str: AI Phishing evaluation
    """
    # Giving the context and request to the AI
    messages = [
    {
        "role": "system",
        "content": (
                "You are an artificial intelligence cybersecurity assistant and you need to detect phishing in emails. Please note that these e-mails have been forwarded before you receive them. "
        ),
    },
    {
        "role": "user",
        "content": (
                "The following email has been forwarded once and attachments might be removed in the process of forwarding. Do you think the initial first email is phishing? Please do not add any formatting to your response. "
                "The Subject is: " + subject +""
                "The Mail is: " + mail +""
        ),
    },
    ]
    # Connecting the client 
    client = OpenAI(api_key=PERPLEX_API_KEY, base_url="https://api.perplexity.ai")
    
    # Getting the response 
    response = client.chat.completions.create(
    model="sonar-pro",
    messages=messages,
    )
    
    # Selecting the actual text from the response 
    completion_content = response.choices[0].message.content
    
    return completion_content

def send_email(subject: str, mail: str) -> None:
    """
    Sends an email message to a server

    Parameters:
    subject (str): Subject of the mail message
    mail (str): Content (body) of the mail message
    """
    # Create the email message
    message = MIMEMultipart()
    message['From'] = SMTP_USERNAME
    message['To'] = REPONSE_RECEIVER_MAIL
    message['Subject'] = subject

    # Email body
    message.attach(MIMEText(mail, 'plain'))

    # Connect to the SMTP server and send the email. Errors are handled in main(),
    # because a mail may only be marked as read once its result has been sent.
    with smtplib.SMTP(SMTP_SERVER, 587) as server:
        server.starttls(context=TLS_CONTEXT)  # Secure the connection with TLS
        server.login(SMTP_USERNAME, SMTP_PASSWORD)
        server.sendmail(SMTP_USERNAME, REPONSE_RECEIVER_MAIL, message.as_string())

def create_mail_response(initial_mail, ai_evaluation) -> str:
    """
    Create a new mail message response out of the initial mail 
    and the AI evaluation of the phishing status

    Parameters:
    initial_mail (str): The initial mail message body
    ai_evaluation (str): The AI evaluation of the given message
    
    Returns:
    str: Mail message response    
    """
    # Starting with the AI Evaluation
    response = "The evaluation of the phishing status is:\n"
    response += ai_evaluation +"\n"
    
    # Adding the initial mail message before ...
    response  += "The initial email was:\n"
    response += initial_mail+"\n"
    
    # ... returning
    return response

def process_mail(conn: imaplib.IMAP4_SSL, uid: bytes) -> None:
    """
    Evaluates a single email and sends the result. If the evaluation fails,
    a notice is sent instead, so no email is skipped silently.

    Parameters:
    conn (imaplib.IMAP4_SSL): The open connection
    uid (bytes): UID of the email
    """
    subject = '(unknown subject)'
    try:
        subject, body = get_mail(conn, uid)
        if not body.strip():
            # Never let the AI judge an empty text, e.g. of an image-only email
            raise ValueError("The email has no readable text")

        # Getting the AI phishing evaluation
        result = get_phish_evaluation(subject, body)

        # Creating the response
        response = create_mail_response(body, result)
        response_subject = 'Phishing evaluation for: ' + subject
    except Exception as e:
        print(f"Error while checking mail {uid.decode()}: {e}")
        response_subject = 'NOT CHECKED: ' + subject
        response = (
            "This email could not be checked for phishing. Please check it manually.\n"
            f"Error: {type(e).__name__}\n"
        )

    # Sending the response
    send_email(response_subject, response)

# Define the main function
def main():
    """
    Main Routine of the Script

    """
    conn = open_mailbox()
    try:
        for uid in get_unread_uids(conn):
            try:
                process_mail(conn, uid)
                mark_as_read(conn, uid)
            except Exception as e:
                # The mail stays unread and is tried again on the next run
                print(f"Error while sending the result for mail {uid.decode()}: {e}")
    finally:
        # close connection
        conn.logout()

# The if __name__ == "__main__" block
if __name__ == "__main__":
    main()
