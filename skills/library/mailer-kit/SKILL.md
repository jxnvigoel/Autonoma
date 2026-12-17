# Outgoing email (mailer-kit)

`from src import mailer; mailer.send(to, subject, text)` writes an .eml file to `APP_DATA_DIR/outbox/` and returns its path. With MAIL_SMTP_HOST set it sends through SMTP instead. Tests read the outbox with `mailer.outbox()`.
