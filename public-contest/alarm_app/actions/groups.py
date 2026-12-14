"""Group management actions used by the HTTP routes."""

from flask import flash, redirect, render_template, request, url_for
from flask_login import current_user

from ..main import Group, LineAccount, User, create_unique_group_invite_code, db

def render_groups_page():
    line_account = LineAccount.query.filter_by(user_id=current_user.id).first()
    return render_template(
        'groups.html',
        user=current_user,
        line_linked=bool(line_account and line_account.line_user_id),
    )


def create_user_group():
    name = request.form.get('name', '').strip()
    if not name:
        flash('グループ名を入力してください。')
        return redirect(url_for('groups'))

    group = Group(
        name=name,
        owner=current_user,
        invite_code=create_unique_group_invite_code()
    )
    group.users.append(current_user)
    db.session.add(group)
    db.session.commit()
    flash(f'グループ「{name}」を作成しました。招待コード: {group.invite_code}')
    return redirect(url_for('groups'))


def join_group_with_invite_code():
    invite_code = request.form.get('invite_code', '').strip().upper()
    group = Group.query.filter_by(invite_code=invite_code).first() if invite_code else None
    if group is None:
        flash('招待コードが正しくありません。')
        return redirect(url_for('groups'))
    if group in current_user.groups:
        flash('すでに参加しているグループです。')
        return redirect(url_for('groups'))

    current_user.groups.append(group)
    db.session.commit()
    flash(f'グループ「{group.name}」に参加しました。')
    return redirect(url_for('groups'))


def regenerate_group_invite_code(group_id):
    group = db.session.get(Group, group_id)
    if group is None or group.owner_id != current_user.id:
        flash('招待コードを再発行できるのはグループ作成者だけです。')
        return redirect(url_for('groups'))

    group.invite_code = create_unique_group_invite_code()
    db.session.commit()
    flash(f'グループ「{group.name}」の招待コードを再発行しました: {group.invite_code}')
    return redirect(url_for('groups'))


def remove_user_from_group(group_id, member_id):
    group = db.session.get(Group, group_id)
    if group is None or group.owner_id != current_user.id:
        flash('メンバーを退出させられるのはグループ管理者だけです。')
        return redirect(url_for('groups'))

    member = db.session.get(User, member_id)
    if member is None or member not in group.users:
        flash('指定されたメンバーはこのグループにいません。')
        return redirect(url_for('groups'))
    if member.id == group.owner_id:
        flash('管理者自身はこの操作で退出させられません。退出する場合は「退出」を押してください。')
        return redirect(url_for('groups'))

    group.users.remove(member)
    db.session.commit()
    flash(f'「{member.username}」をグループ「{group.name}」から退出させました。')
    return redirect(url_for('groups'))


def leave_user_group(group_id):
    group = db.session.get(Group, group_id)
    if group is None or group not in current_user.groups:
        flash('参加中のグループではありません。')
        return redirect(url_for('groups'))

    if group.owner_id == current_user.id:
        remaining_members = [member for member in group.users if member.id != current_user.id]
        if remaining_members:
            group.owner = min(remaining_members, key=lambda member: member.id)
        else:
            group_name = group.name
            db.session.delete(group)
            db.session.commit()
            flash(f'最後のメンバーが退出したため、グループ「{group_name}」を削除しました。')
            return redirect(url_for('groups'))

    current_user.groups.remove(group)
    db.session.commit()
    flash(f'グループ「{group.name}」から退出しました。')
    return redirect(url_for('groups'))

