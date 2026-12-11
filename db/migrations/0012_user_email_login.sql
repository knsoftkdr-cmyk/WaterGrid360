-- Users can sign in with their email as well as their username, so an email may belong to one user only.
create unique index app_user_email_uq on wg.app_user (lower(email)) where email is not null;
