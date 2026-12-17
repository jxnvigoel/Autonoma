# Contact form (contact-form)

`/contact.html` posts to `POST /api/v1/contact` -> 201. A filled hidden `website` field (bots) is accepted silently and dropped. Admins list messages at `GET /api/v1/contact`.
