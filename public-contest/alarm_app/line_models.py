"""Durable LINE destinations and notification outbox."""
from .main import db


class LineDestination(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    group_id = db.Column(db.String(100), unique=True, nullable=False)
    name = db.Column(db.String(255), nullable=False, default='LINEグループ')
    active = db.Column(db.Boolean, nullable=False, default=True)
    event_at = db.Column(db.BigInteger, nullable=False, default=0)


class UserLineDestination(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    destination_id = db.Column(db.Integer, db.ForeignKey('line_destination.id'), nullable=False)
    enabled = db.Column(db.Boolean, nullable=False, default=True)
    event_at = db.Column(db.BigInteger, nullable=False, default=0)
    __table_args__ = (db.UniqueConstraint('user_id', 'destination_id'),)


class LineDestinationCode(db.Model):
    user_id = db.Column(db.Integer, primary_key=True)
    digest = db.Column(db.String(64), unique=True, nullable=False)
    expires = db.Column(db.BigInteger, nullable=False)


class LineEvent(db.Model):
    id = db.Column(db.String(100), primary_key=True)


class LineRecovery(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    request_digest = db.Column(db.String(64), nullable=False, unique=True)
    browser_digest = db.Column(db.String(64), nullable=False, index=True)
    origin_digest = db.Column(db.String(64), nullable=False, index=True)
    expires_at = db.Column(db.BigInteger, nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), index=True)
    line_user_id = db.Column(db.String(100))
    auth_version = db.Column(db.Integer)
    confirmation_digest = db.Column(db.String(64))
    attempts = db.Column(db.Integer, nullable=False, default=0)
    state = db.Column(db.String(16), nullable=False, default='issued')


class ShameNotification(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    identity = db.Column(db.String(200), unique=True, nullable=False)
    user_id = db.Column(db.Integer, nullable=False)
    text = db.Column(db.Text)
    lease_until = db.Column(db.BigInteger, nullable=False, default=0)


class LineDelivery(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    notification_id = db.Column(db.Integer, db.ForeignKey('shame_notification.id'), nullable=False)
    binding_id = db.Column(db.Integer, db.ForeignKey('user_line_destination.id'), nullable=False)
    retry_key = db.Column(db.String(36), nullable=False)
    state = db.Column(db.String(20), nullable=False, default='pending')
    attempts = db.Column(db.Integer, nullable=False, default=0)
    due = db.Column(db.BigInteger, nullable=False)
    created = db.Column(db.BigInteger, nullable=False)
    error = db.Column(db.String(80))
    __table_args__ = (db.UniqueConstraint('notification_id', 'binding_id'),)
