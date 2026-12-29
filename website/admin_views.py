import io
import calendar
from datetime import datetime, timedelta, timezone 
from flask import send_file
from flask import Blueprint, current_app, render_template, redirect, request, url_for, flash, jsonify, session
from flask_login import login_required, current_user
from flask import send_file

from .models import User, Registration, Status, Schedule, db
from algorithms.schedule_agent import DayOfWeek, ScheduleAgent, convert_day_to_numeric, convert_numeric_to_day

# from sqlalchemy import func
from datetime import datetime, timedelta
import pytz
from typing import Any, cast
from firebase_admin import firestore
from google.cloud.firestore_v1.client import Client as FirestoreClient
from google.cloud.firestore import SERVER_TIMESTAMP
from google.cloud.firestore_v1.base_document import DocumentSnapshot
import pandas as pd

# Import các hàm tiện ích và cơ chế cache từ utils.py
from website.utils import send_mail_based_on_admin_config, cache_result, clear_universal_cache, get_year_week_num, get_next_year_week_num


admin_views = Blueprint('admin_views', __name__)

def get_db() -> FirestoreClient:
    return cast(FirestoreClient, firestore.client())

db = get_db()

# --- CÁC HÀM LẤY DỮ LIỆU TỪ FIRESTORE (ÁP DỤNG DECORATOR CACHE 30 GIÂY) ---

@cache_result(ttl=30)
def get_schedules_from_db():
    """Lấy danh sách toàn bộ schedules có cache"""
    print("[DEBUG] Đang gọi Firestore lấy danh sách schedules...")
    docs = db.collection('schedules').stream()
    return [doc.to_dict() for doc in docs]

@cache_result(ttl=30)
def get_users_from_db():
    """Lấy danh sách toàn bộ users có cache"""
    print("[DEBUG] Đang gọi Firestore lấy danh sách users...")
    users_stream = db.collection('users').stream()
    users_list = []
    for doc in users_stream:
        u_data = doc.to_dict() or {}
        u_data['id'] = doc.id
        users_list.append(u_data)
    return users_list


def get_working_days(selected_days):
    if selected_days is None or selected_days == "" or selected_days == "--":
        return "--"

    all_days = ["T2", "T3", "T4", "T5", "T6", "T7", "CN"]

    if isinstance(selected_days, str):
        excluded_values = selected_days.split(",")
    elif isinstance(selected_days, (list, tuple, set)):
        excluded_values = selected_days
    else:
        return "--"

    day_aliases = {
        "THỨ HAI": "T2",
        "THỨ BA": "T3",
        "THỨ TƯ": "T4",
        "THỨ NĂM": "T5",
        "THỨ SÁU": "T6",
        "THỨ BẢY": "T7",
        "CHỦ NHẬT": "CN",
    }

    excluded_days = set()

    for value in excluded_values:
        if not isinstance(value, str):
            continue

        normalized = value.strip().upper()
        normalized = day_aliases.get(normalized, normalized)
        excluded_days.add(normalized)

    working_days = [
        day for day in all_days
        if day not in excluded_days
    ]

    return ", ".join(working_days) if working_days else "Không có ngày làm"

def get_week_date_range(year, week_number):
    try:
        start_of_week = datetime.strptime(f'{year}-W{week_number}-1', "%Y-W%W-%u")
    except ValueError:
        first_day_of_year = datetime(year, 1, 1)
        start_of_week = first_day_of_year + timedelta(days=(week_number - 1) * 7 - first_day_of_year.weekday())
    
    start_of_week = start_of_week.replace(hour=0, minute=0, second=0, microsecond=0)
    end_of_week = start_of_week + timedelta(days=6, hours=23, minutes=59, seconds=59)
    return start_of_week, end_of_week

@admin_views.route('/home')
@login_required
def admin_home():
    users_ref = User.get_all()
    all_users = []

    for doc in users_ref:
        u_data = doc.to_dict() or {}
        # Check if role_id is 2 (safe conversion to int in case it's stored as a string/int)
        if int(u_data.get('role_id', 0)) == 2:
            u_data['id'] = doc.id
            all_users.append(u_data)
        
    total_people = len(all_users)

    # Trả về một list các bản ghi đăng ký
    registrations = Registration.get_current_week() or []
    # Get registrations for the next week
    next_year, next_week = get_next_year_week_num()
    next_registrations = Registration.get_year_week(next_year, next_week) or []
    registrations = registrations + next_registrations
        # Normalize leave days for the admin schedule display
    day_map = {"T2": 1, "T3": 2, "T4": 3, "T5": 4, "T6": 5, "T7": 6, "CN": 7}
    display_registrations = []
    for reg in registrations:
        numeric_days = reg.get("selected_days_numeric")
        if not numeric_days:
            raw = reg.get("selected_days") or ""
            days = raw.split(",") if isinstance(raw, str) else raw
            numeric_days = [day_map[d.strip().upper()] for d in days
                            if isinstance(d, str) and d.strip().upper() in day_map]
        display_registrations.append({**reg, "selected_days": numeric_days})
    registrations = display_registrations

    # Include next week's registrations
    
    

    # Tính số người ĐÃ đăng ký (số lượt đăng ký duy nhất dựa trên user_id)
    registered_user_ids = {r.user_id for r in registrations if hasattr(r, 'user_id')}
    # Count only current-week registrations from the dashboard roster.
    current_year, current_week = get_year_week_num()
    roster_ids = {u["id"] for u in all_users}
    registered_user_ids.update(
    r.get("user_id")
    for r in registrations
    if isinstance(r, dict) and r.get("user_id")
    and (r.get("year"), r.get("week")) == (current_year, current_week)
    and r["user_id"] in roster_ids
)
    registered_count = len(registered_user_ids)
    # Số người CHƯA đăng ký
    unregistered_count = max(0, total_people - registered_count)
    
    statuses = Status.get_all()
    
    # if reg_list:
    #     reg_data = reg_list[0].to_dict() or {}
    #     if reg_data.get('selected_days') and reg_data.get('session'):
    #         registered += 1
    #     else:
    #         not_registered += 1
    # else:
    #     not_registered += 1
    year, week = get_year_week_num()
    schedule_obj = Schedule.get_schedule(year, week)
    current_schedule = schedule_obj.to_dict() if schedule_obj else {}
    if schedule_obj:
        start_date = datetime.fromisocalendar(current_schedule["year"], current_schedule["week"], 1)
        current_schedule["start_date"] = start_date
        current_schedule["end_date"] = start_date + timedelta(days=6)

    year, week = get_next_year_week_num()
    schedule_obj = Schedule.get_schedule(year, week)
    next_schedule = schedule_obj.to_dict() if schedule_obj else {}
    if schedule_obj:
        start_date = datetime.fromisocalendar(next_schedule["year"], next_schedule["week"], 1)
        next_schedule["start_date"] = start_date
        next_schedule["end_date"] = start_date + timedelta(days=6)

    return render_template(
        'admin/admin_home.html',
        user=current_user,
        users=all_users,
        total_people=total_people,unregistered_count=unregistered_count,
        registered_count=registered_count,
        current_schedule=current_schedule,
        next_schedule=next_schedule,
        registrations=registrations,
        statuses = statuses
    )

@admin_views.route('/scheduleList')
@login_required
def admin_scheduleList():
    if current_user.role_id != 1:
        flash('Bạn không có quyền truy cập trang này!', 'danger')
        return redirect(url_for('admin_views.admin_home'))

    now = datetime.now()
    current_year = request.args.get('year', default=now.year, type=int)
    default_week = now.isocalendar()[1]
    current_week = request.args.get('week', default=default_week, type=int)
    
    start_date, end_date = get_week_date_range(current_year, current_week)
    
    db = get_db()
    users_ref = db.collection('users').where('role_id', '!=', 1).stream()
    schedules_data = []
    
    for u_doc in users_ref:
        user_info = u_doc.to_dict() or {}
        user_id = u_doc.id
        
        raw_name = user_info.get('full_name') or user_info.get('user_name', 'Không rõ')
        short_name = raw_name.strip().split(" ")[-1] if raw_name else "Thành viên"
        
        regs_ref = db.collection('registrations').where('user_id', '==', user_id).where('week_number', '==', current_week).limit(1).stream()
        reg_list = list(regs_ref)
        
        reg_data = reg_list[0].to_dict() if reg_list else None
        reg_id = reg_list[0].id if reg_list else None
        
        actual_days = get_working_days(reg_data.get('selected_days')) if reg_data and reg_data.get('selected_days') else "--"
        
        status_name = "Chưa đăng ký"
        if reg_data and reg_data.get('status_id'):
            status_doc = db.collection('statuses').document(str(reg_data.get('status_id'))).get()
            if status_doc.exists:
                status_dict = status_doc.to_dict() or {}
                status_name = status_dict.get('name', 'Chưa đăng ký')

        created_at_str = "--"
        if reg_data and reg_data.get('created_at'):
            created_at_val = reg_data.get('created_at')
            if isinstance(created_at_val, datetime):
                created_at_str = created_at_val.strftime('%d/%m/%Y %H:%M')

        schedules_data.append({
            "id": reg_id,
            "ho_ten": raw_name,
            "ten_rut_gon": short_name,
            "gmail": user_info.get('email'),
            "ngay_chon": created_at_str,
            "selected_days": actual_days,
            "session": reg_data.get('session') if reg_data else "--",
            "status_name": status_name
        })
        
    prev_week = current_week - 1
    prev_year = current_year
    if prev_week < 1:
        prev_week = 52
        prev_year -= 1
        
    next_week = current_week + 1
    next_year = current_year
    if next_week > 52:
        next_week = 1
        next_year += 1
        
    return render_template(
        'admin/admin_scheduleList.html', 
        users_schedules=schedules_data,
        user=current_user,
        current_week=current_week,
        current_year=current_year,
        start_date=start_date,
        end_date=end_date,
        prev_week=prev_week,
        prev_year=prev_year,
        next_week=next_week,
        next_year=next_year
    )
    
def get_user_registration_days(user_id: int) -> list:
    """
    Lấy danh sách các ngày mà người dùng đã đăng ký.
    
    Args:
        user_id (int): ID của người dùng.
        
    Returns:
        list: Danh sách các ngày đã đăng ký (dạng số nguyên).
    """
    reg = Registration.get_latest(user_id)
    
    registration_days = []
    if reg and reg.selected_days:
        # If selected_days is already a list (e.g. ['monday', 'tuesday'] or [1, 2])
        days_list = reg.selected_days if isinstance(reg.selected_days, list) else reg.selected_days.split(',')
        
        for day in days_list:
            numeric_day = convert_day_to_numeric(day)
            if numeric_day is not None and DayOfWeek.MONDAY.value <= numeric_day <= DayOfWeek.SUNDAY.value:
                registration_days.append(numeric_day)
                
    return registration_days

def get_users_data() -> list:
    users_data = []
    for user in User.query.all():
        users_data.append(User(
            name=user.user_name,
            email=user.email,
            role_id=user.role_id,
            userID=user.id,
            unavailable_days=get_user_registration_days(user.id)
        ))
    return users_data

def RunScheduleAgent(num_days: int, num_users_per_day: int) -> ScheduleAgent:
    users_data = get_users_data()
    schedule_agent = ScheduleAgent(users=users_data, NumOfSchedDays=num_days, NumOfUsersPerDay=num_users_per_day)
    schedule_agent.create_schedule(max_days_per_user=2)
    return schedule_agent


@admin_views.route('/approve-schedule/<string:reg_id>', methods=['POST'])
@login_required
def approve_schedule(reg_id):
    if current_user.role_id != 1:
        return jsonify({'status': 'error', 'message': 'Bạn không có quyền thực hiện thao tác này!'}), 403

    try:
        db = get_db()
        reg_ref = db.collection('registrations').document(reg_id)
        if not reg_ref.get().exists:
            return jsonify({'status': 'error', 'message': 'Không tìm thấy thông tin đăng ký!'}), 404
        
        statuses_ref = db.collection('statuses').where('name', '==', 'Đã duyệt').limit(1).stream()
        status_list = list(statuses_ref)
        if not status_list:
            return jsonify({'status': 'error', 'message': 'Không tìm thấy trạng thái "Đã duyệt" trong CSDL!'}), 400
            
        approved_status_id = status_list[0].id
        reg_ref.update({
    'status_id': approved_status_id,
    'is_accepted': True
})
        
        return jsonify({'status': 'success', 'message': 'Đã duyệt lịch thành công!'})
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500

@admin_views.route(
    "/decline-schedule/<string:reg_id>",
    methods=["POST"],
)
@login_required
def decline_schedule(reg_id):
    if current_user.role_id != 1:
        return jsonify({
            "status": "error",
            "message": "Bạn không có quyền thực hiện thao tác này!",
        }), 403

    db = get_db()

    try:
        registration_ref = db.collection("registrations").document(reg_id)
        registration = cast(DocumentSnapshot, registration_ref.get())

        if not registration.exists:
            return jsonify({
                "status": "error",
                "message": "Không tìm thấy thông tin đăng ký!",
            }), 404

        registration_data = registration.to_dict() or {}

        declined_statuses = list(
            db.collection("statuses")
            .where("name", "==", "Đã từ chối")
            .limit(1)
            .stream()
        )

        if declined_statuses:
            declined_status_id = declined_statuses[0].id
        else:
            declined_status_ref = db.collection("statuses").document()
            declined_status_ref.set({"name": "Đã từ chối"})
            declined_status_id = declined_status_ref.id

        registration_ref.update({
    "status_id": declined_status_id,
    "is_accepted": False
})
        clear_universal_cache()

        user_id = registration_data.get("user_id")
        user_data = {}

        if user_id:
            user_ref = db.collection("users").document(str(user_id))
            user_doc = cast(DocumentSnapshot, user_ref.get())

            if user_doc.exists:
                user_data = user_doc.to_dict() or {}

        email = (user_data.get("email") or "").strip()

        if email:
            subject = "Thông báo từ chối đăng ký"
            body = (
                f"Xin chào {user_data.get('user_name', '')},\n\n"
                "Đơn đăng ký lịch trực của bạn đã bị từ chối. "
                "Vui lòng liên hệ để biết thêm chi tiết.\n\n"
                f"Link đăng ký lịch: "
                f"{url_for('client_views.client_shift', _external=True)}\n\n"
                "Trân trọng."
            )

            send_mail_based_on_admin_config(subject, [email], body)

        return jsonify({
            "status": "success",
            "message": "Đã từ chối đơn thành công!",
        }), 200

    except Exception as exc:
        return jsonify({
            "status": "error",
            "message": str(exc),
        }), 500
@admin_views.route('/approve-change/<string:reg_id>', methods=['POST'])
@login_required
def approve_change(reg_id):
    if current_user.role_id != 1:
        return jsonify({
            'status': 'error',
            'message': 'Bạn không có quyền thực hiện thao tác này!'
        }), 403

    try:
        reg_ref = db.collection('registrations').document(reg_id)
        reg_doc = cast(Any, reg_ref.get())

        if not reg_doc.exists:
            return jsonify({
                'status': 'error',
                'message': 'Không tìm thấy lịch trực!'
            }), 404

        reg = reg_doc.to_dict() or {}
        new_days = reg.get('pending_selected_days')

        if not reg.get('has_pending_change') or not new_days:
            return jsonify({
                'status': 'error',
                'message': 'Lịch này không có yêu cầu đổi nào!'
            }), 400

        confirmed_statuses = list(
            db.collection('statuses')
            .where('name', '==', 'Đã xác nhận')
            .limit(1)
            .stream()
        )

        if not confirmed_statuses:
            return jsonify({
                'status': 'error',
                'message': 'Không tìm thấy trạng thái "Đã xác nhận" trong CSDL!'
            }), 400
        #Convert updated day-off codes into numeric values for the scheduling algorithm.
        all_days = ["T2", "T3", "T4", "T5", "T6", "T7", "CN"]

        days_list = (
            new_days.split(",")
            if isinstance(new_days, str)
            else new_days
        )

        new_days_numeric = [
        all_days.index(day.strip().upper()) + 1
         for day in days_list
         if isinstance(day, str) and day.strip().upper() in all_days
]
        reg_ref.update({
            'selected_days': new_days,
            'selected_days_numeric': new_days_numeric,  
            'is_accepted': True,
            'session': reg.get('pending_session') or reg.get('session'),
            'status_id': confirmed_statuses[0].id,
            'has_pending_change': False,
            'pending_selected_days': None,
            'pending_session': None,
            'change_requested_at': None,
            'confirmed_at': SERVER_TIMESTAMP,
        })
        clear_universal_cache()

        db.collection('notifications').add({
            'user_id': reg.get('user_id'),
            'title': 'Yêu cầu đổi lịch đã được duyệt',
            'message': (
                f"Admin đã duyệt yêu cầu đổi lịch tuần "
                f"{reg.get('week_number')} của bạn."
            ),
            'status': 'approved',
            'is_read': False,
            'created_at': datetime.now(),
        })

        return jsonify({
            'status': 'success',
            'message': 'Đã duyệt yêu cầu đổi lịch!'
        })

    except Exception as e:
        return jsonify({
            'status': 'error',
            'message': str(e)
        }), 500

@admin_views.route('/schedule/add-users', methods=['POST'])
@login_required
def schedule_add_users():
    if current_user.role_id != 1:
        return jsonify({'status': 'error', 'message': 'Bạn không có quyền thực hiện thao tác này!'}), 403
    try:
        # Extract data from JSON payload or fallback to Form Data
        data = request.get_json(silent=True) or request.form

        user_ids = data.get('user_ids')
        day_of_week = data.get('day_of_week')
        week = data.get('week')
        year = data.get('year')
        
        # Validate required inputs
        if not user_ids or day_of_week is None or not week:
            return jsonify({
                'status': 'error',
                'message': 'Thiếu thông tin bắt buộc (user_ids day_of_week, week_num)!'
            }), 400

        # Execute class static method
        success = Schedule.add_users(
            user_ids=user_ids,
            day_of_week=day_of_week,
            year=int(year),
            week=int(week)
        )

        if success:
            return jsonify({
                'status': 'success',
                'message': 'Thêm dân quân vào lịch trực thành công!'
            }), 200
        else:
            return jsonify({
                'status': 'error',
                'message': 'Không tìm thấy dữ liệu lịch trực cho tuần này hoặc thêm thất bại!'
            }), 400
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500
    
@admin_views.route('/schedule/remove-user', methods=['POST'])
@login_required
def schedule_remove_user():
    if current_user.role_id != 1:
        return jsonify({'status': 'error', 'message': 'Bạn không có quyền thực hiện thao tác này!'}), 403
    try:
        # Extract data from JSON payload or fallback to Form Data
        data = request.get_json(silent=True) or request.form

        user_id = data.get('user_id')
        day_of_week = data.get('day_of_week')
        week = data.get('week')
        year = data.get('year')

        # Validate required inputs
        if not user_id or day_of_week is None or not week:
            return jsonify({
                'status': 'error',
                'message': 'Thiếu thông tin bắt buộc (user_id, day_of_week, week, year)!'
            }), 400

        # Execute class static method
        success = Schedule.remove_user(
            user_id=user_id,
            day_of_week=day_of_week,
            year=int(year),
            week=int(week)
        )

        if success:
            return jsonify({
                'status': 'success',
                'message': 'Xóa dân quân khỏi ngày trực thành công!'
            }), 200
        else:
            return jsonify({
                'status': 'error',
                'message': 'Không tìm thấy dữ liệu lịch trực cho tuần này hoặc xóa thất bại!'
            }), 400
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500
    
@admin_views.route('/schedule/move-user', methods=['POST'])
@login_required
def schedule_move_user():
    if current_user.role_id != 1:
        return jsonify({'status': 'error', 'message': 'Bạn không có quyền thực hiện thao tác này!'}), 403

    try:
        data = request.get_json(silent=True) or request.form

        user_id = data.get('user_id')
        current_day = data.get('current_day_of_week')
        selected_day = data.get('selected_day_of_week')
        week = data.get('week')
        year = data.get('year')

        if not user_id or current_day is None or selected_day is None or not week or not year:
            return jsonify({
                'status': 'error',
                'message': 'Thiếu thông tin bắt buộc (user_id, current_day_of_week, selected_day_of_week, week, year)!'
            }), 400

        # Execute Schedule class method
        success = Schedule.move_user(
            user_id=user_id,
            current_day_of_week=current_day,
            selected_day_of_week=selected_day,
            year=int(year),
            week=int(week)
        )

        if success:
            return jsonify({
                'status': 'success',
                'message': 'Chuyển lịch trực thành công!'
            }), 200
        else:
            return jsonify({
                'status': 'error',
                'message': 'Di chuyển lịch thất bại!'
            }), 400

    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500

@admin_views.route('/schedule/regenerate', methods=['POST'])
@login_required
def schedule_regenerate():
    if current_user.role_id != 1:
        return jsonify({'status': 'error', 'message': 'Bạn không có quyền thực hiện thao tác này!'}), 403

    try:
        data = request.get_json(silent=True) or request.form

        user_ids = data.get('user_ids')
        year = data.get('year')
        week = data.get('week')

        if not user_ids or not week or not year:
            return jsonify({
                'status': 'error',
                'message': 'Thiếu thông tin bắt buộc (user_ids, week, year)!'
            }), 400

        # Execute Schedule class method
        success = Schedule.regenerate(
            user_ids=user_ids,
            year=int(year),
            week=int(week)
        )
        
        if success:
            return jsonify({
                'status': 'success',
                'message': 'Tạo lại lịch trực thành công!',
                'schedule': success.to_dict(),
            }), 200
        else:
            return jsonify({
                'status': 'error',
                'message': 'Tạo lại lịch trực thất bại!'
            }), 400

    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500

@admin_views.route('/reject-change/<string:reg_id>', methods=['POST'])
@login_required
def reject_change(reg_id):
    if current_user.role_id != 1:
        return jsonify({
            'status': 'error',
            'message': 'Bạn không có quyền thực hiện thao tác này!'
        }), 403

    try:
        reg_ref = db.collection('registrations').document(reg_id)
        reg_doc = cast(Any, reg_ref.get())

        if not reg_doc.exists:
            return jsonify({
                'status': 'error',
                'message': 'Không tìm thấy lịch trực!'
            }), 404

        reg = reg_doc.to_dict() or {}

        if not reg.get('has_pending_change'):
            return jsonify({
                'status': 'error',
                'message': 'Lịch này không có yêu cầu đổi nào!'
            }), 400

        reg_ref.update({
            'has_pending_change': False,
            'pending_selected_days': None,
            'pending_session': None,
            'change_requested_at': None,
        })
        clear_universal_cache()

        db.collection('notifications').add({
            'user_id': reg.get('user_id'),
            'title': 'Yêu cầu đổi lịch bị từ chối',
            'message': (
                f"Admin đã từ chối yêu cầu đổi lịch tuần "
                f"{reg.get('week_number')} của bạn. Lịch cũ được giữ nguyên."
            ),
            'status': 'rejected',
            'is_read': False,
            'created_at': datetime.now(),
        })

        return jsonify({
            'status': 'success',
            'message': 'Đã từ chối yêu cầu đổi lịch!'
        })

    except Exception as e:
        return jsonify({
            'status': 'error',
            'message': str(e)
        }), 500
@admin_views.route('/generate-schedule', methods=['POST'])
@login_required
def generate_schedule():
    if current_user.role_id != 1:
        flash('Bạn không có quyền thực hiện chức năng này!', 'danger')
        return redirect(url_for('admin_views.admin_home'))

    action = request.form.get('action_generate') or request.form.get('action_confirm') or request.form.get('action_cancel')
    data = request.get_json(silent=True) or request.form
    db = get_db()
    
    target_week_type = data.get('target_week_type')
    is_next_week = True if target_week_type == 'next' else False
    
    schedule_obj = Schedule.create(is_next_week)
    # schedule_obj = False
    current_week = get_year_week_num()
            
    if schedule_obj:
        flash(f'Đã generate lịch.', 'info')
    return redirect(url_for('admin_views.admin_home'))

    try:
        vietnam_tz = pytz.timezone('Asia/Ho_Chi_Minh')
        current_week = get_year_week_num()

        statuses_ref = db.collection('statuses').where('name', '==', 'Đã duyệt').limit(1).stream()
        status_list = list(statuses_ref)
        approved_status_id = status_list[0].id if status_list else None

        if action == 'generate':
            if not approved_status_id:
                flash('Không tìm thấy trạng thái "Đã duyệt"!', 'warning')
                return redirect(url_for('admin_views.admin_home'))

            approved_regs = list(db.collection('registrations').where('status_id', '==', approved_status_id).where('week_number', '==', current_week).stream())
            if not approved_regs:
                flash('Không có lịch nào đã duyệt của tuần này để generate!', 'warning')
                return redirect(url_for('admin_views.admin_home'))

            session.modified = True
            
            schedule_obj = Schedule.create(None, None)
            
            if schedule_obj:
                flash(f'Đã generate lịch tuần {current_week}. Nhấn Xác nhận để lưu hoặc Hủy để bỏ.', 'info')
            return redirect(url_for('admin_views.admin_home'))

        elif action == 'confirm':
            conf_ref = db.collection('statuses').where('name', '==', 'Đã xác nhận').limit(1).stream()
            conf_list = list(conf_ref)
            if not conf_list:
                new_status_ref = db.collection('statuses').document()
                new_status_ref.set({'name': 'Đã xác nhận'})
                confirmed_status_id = new_status_ref.id
            else:
                confirmed_status_id = conf_list[0].id

            batch = db.batch()
            regs_to_update = db.collection('registrations').where('status_id', '==', approved_status_id).where('week_number', '==', current_week).stream()
            
            updated_count = 0
            for doc in regs_to_update:
                batch.update(doc.reference, {'status_id': confirmed_status_id})
                updated_count += 1
            batch.commit()
            
            flash(f'Lưu thành công {updated_count} lịch trực tuần {current_week} lên trang client!', 'success') 
            return redirect(url_for('admin_views.admin_home'))

        elif action == 'cancel':
            flash('Đã hủy thao tác tạo lịch.', 'info')
            return redirect(url_for('admin_views.admin_home'))

    except Exception as e:
        flash(f'Lỗi khi generate lịch: {str(e)}', 'danger')

    return redirect(url_for('admin_views.admin_home'))
# @admin_views.route('/generate-schedule', methods=['POST'])
# @login_required
# def generate_schedule():
#     if current_user.role_id != 1:
#         flash('Bạn không có quyền thực hiện chức năng này!', 'danger')
#         return redirect(url_for('admin_views.admin_home'))

#     action = request.form.get('action_generate') or request.form.get('action_confirm') or request.form.get('action_cancel')
#     db = get_db()

#     try:
#         vietnam_tz = pytz.timezone('Asia/Ho_Chi_Minh')
#         current_week = datetime.now(vietnam_tz).isocalendar()[1]

#         statuses_ref = db.collection('statuses').where('name', '==', 'Đã duyệt').limit(1).stream()
#         status_list = list(statuses_ref)
#         approved_status_id = status_list[0].id if status_list else None

#         if action == 'generate':
#             if not approved_status_id:
#                 flash('Không tìm thấy trạng thái "Đã duyệt"!', 'warning')
#                 return redirect(url_for('admin_views.admin_home'))

#             approved_regs = list(db.collection('registrations').where('status_id', '==', approved_status_id).where('week_number', '==', current_week).stream())
#             if not approved_regs:
#                 flash('Không có lịch nào đã duyệt của tuần này để generate!', 'warning')
#                 return redirect(url_for('admin_views.admin_home'))

#             session.modified = True
#             flash(f'Đã generate lịch tuần {current_week}. Nhấn Xác nhận để lưu hoặc Hủy để bỏ.', 'info')
#             return redirect(url_for('admin_views.admin_home'))

#         elif action == 'confirm':
#             conf_ref = db.collection('statuses').where('name', '==', 'Đã xác nhận').limit(1).stream()
#             conf_list = list(conf_ref)
#             if not conf_list:
#                 new_status_ref = db.collection('statuses').document()
#                 new_status_ref.set({'name': 'Đã xác nhận'})
#                 confirmed_status_id = new_status_ref.id
#             else:
#                 confirmed_status_id = conf_list[0].id

#             batch = db.batch()
#             regs_to_update = db.collection('registrations').where('status_id', '==', approved_status_id).where('week_number', '==', current_week).stream()
            
#             updated_count = 0
#             for doc in regs_to_update:
#                 batch.update(doc.reference, {'status_id': confirmed_status_id})
#                 updated_count += 1
#             batch.commit()
            
#             flash(f'Lưu thành công {updated_count} lịch trực tuần {current_week} lên trang client!', 'success')
#             return redirect(url_for('admin_views.admin_home'))

#         elif action == 'cancel':
#             flash('Đã hủy thao tác tạo lịch.', 'info')
#             return redirect(url_for('admin_views.admin_home'))

#     except Exception as e:
#         flash(f'Lỗi khi generate lịch: {str(e)}', 'danger')

#     return redirect(url_for('admin_views.admin_home'))

@admin_views.route('/request', methods=['GET'])
@login_required
def admin_request():
    if current_user.role_id != 1:
        flash('Bạn không có quyền truy cập trang này!', 'danger')
        return redirect(url_for('admin_views.admin_home'))

    now = datetime.now()
    selected_month = request.args.get('month', default=now.month, type=int)
    selected_year = request.args.get('year', default=now.year, type=int)

    if selected_month not in range(1, 13):
        selected_month = now.month
    if selected_year < 2000 or selected_year > 2100:
        selected_year = now.year

    month_weeks = build_month_weeks_matrix(selected_year, selected_month)
    allowed_keys = {(w['week_year'], w['week_number']) for w in month_weeks}

    # Nạp trước user/status để không đọc Firestore lặp lại cho từng đơn
    users_cache = {}
    for u in get_users_from_db():
        users_cache[str(u.get('id'))] = u

    statuses_cache = {}
    for s_doc in db.collection('statuses').stream():
        statuses_cache[str(s_doc.id)] = (s_doc.to_dict() or {}).get('name', 'Chờ xác thực')

    regs_by_week = {}

    for reg_doc in db.collection('registrations').stream():
        reg = reg_doc.to_dict() or {}
        selected_days = reg.get('selected_days')

        if not selected_days:
            continue
        if isinstance(selected_days, str) and selected_days.strip() in ('', '--'):
            continue
        if not isinstance(selected_days, (str, list, tuple, set)):
            continue

        week_key = _resolve_registration_week(reg)
        if week_key not in allowed_keys:
            continue

        user_info = users_cache.get(str(reg.get('user_id'))) or {}
        raw_name = user_info.get('full_name') or user_info.get('user_name') or 'Không rõ'

        status_id = reg.get('status_id')
        status_name = statuses_cache.get(str(status_id), 'Chờ xác thực') if status_id else 'Chờ xác thực'

        created_at_dt = reg.get('created_at')
        if isinstance(created_at_dt, datetime):
            created_at_str = created_at_dt.strftime('%d/%m/%Y %H:%M')
            created_at_ts = created_at_dt.timestamp()
        else:
            created_at_str = '--'
            created_at_ts = 0

        regs_by_week.setdefault(week_key, []).append({
            'id': reg_doc.id,
            'ho_ten': raw_name,
            'gmail': user_info.get('email') or 'Không rõ',
            'created_at': created_at_str,
            'created_at_ts': created_at_ts,
            'selected_days': get_working_days(selected_days),
            'status_name': status_name,
        })

    weeks_data = []
    total_pending = 0
    total_done = 0

    for week in month_weeks:
        key = (week['week_year'], week['week_number'])
        schedules = regs_by_week.get(key)
        if not schedules:
            continue

        schedules.sort(key=lambda item: item['created_at_ts'], reverse=True)
        pending_count = sum(
            1 for item in schedules if item['status_name'] in PENDING_STATUS_NAMES
        )
        total_pending += pending_count
        total_done += len(schedules) - pending_count

        weeks_data.append({
            'week_number': week['week_number'],
            'week_year': week['week_year'],
            'start_date': week['start_date'],
            'end_date': week['end_date'],
            'schedules': schedules,
            'pending_count': pending_count,
            'is_open': False,
        })

    iso = now.isocalendar()
    current_key = (iso[0], iso[1])
    if weeks_data:
        week_keys = [(w['week_year'], w['week_number']) for w in weeks_data]
        if current_key in week_keys:
            weeks_data[week_keys.index(current_key)]['is_open'] = True
        else:
            weeks_data[0]['is_open'] = True

    return render_template(
        'admin/admin_request.html',
        weeks_data=weeks_data,
        selected_month=selected_month,
        selected_year=selected_year,
        total_pending=total_pending,
        total_done=total_done,
        user=current_user,
    )


@admin_views.route('/user-detail/<string:id>')
@login_required
def admin_registration():
    vietnam_tz = pytz.timezone('Asia/Ho_Chi_Minh')
    current_week = datetime.now(vietnam_tz).isocalendar()[1]
    
    conf_ref = db.collection('statuses').where('name', '==', 'Đã xác nhận').limit(1).stream()
    conf_list = list(conf_ref)
    
    registrations = []
    if conf_list:
        confirmed_status_id = conf_list[0].id
        regs_stream = db.collection('registrations').where('week_number', '==', current_week).where('status_id', '==', confirmed_status_id).stream()
        registrations = [doc.to_dict() or {} for doc in regs_stream]

    all_days_in_week = ["T2", "T3", "T4", "T5", "T6", "T7", "CN"]
    working_counts = {day: 0 for day in all_days_in_week}
    total_capacity = 4  

    for reg in registrations:
        raw_off_days = reg.get('selected_days')
        if isinstance(raw_off_days, str):
            raw_values = raw_off_days.split(",")
        elif isinstance(raw_off_days, (list, tuple, set)):
            raw_values = raw_off_days
        else:
            raw_values = []

        off_days_list = [
            str(d).strip().replace('Thứ ', 'T').replace('Chủ Nhật', 'CN')
            for d in raw_values
            if str(d).strip()
        ]
        working_days = [d for d in all_days_in_week if d not in off_days_list]

        for day in working_days:
            if day in working_counts:
                working_counts[day] += 1
                
    allowed_off_days = getattr(current_user, 'allowed_off_days', 2)
    return render_template(
        'admin/admin_registration.html',
        user=current_user,
        working_counts=working_counts,
        total_capacity=total_capacity,
        allowed_off_days=allowed_off_days
    )


@admin_views.route('/user-detail/<string:id>')
@login_required
def admin_user_detail(id: str):
    if current_user.role_id != 1:
        flash('Bạn không có quyền truy cập!', 'danger')
        return redirect(url_for('admin_views.admin_home'))
        
    db = get_db()
    u_doc = db.collection('users').document(id).get()
    if not u_doc.exists:
        flash('Không tìm thấy người dùng!', 'danger')
        return redirect(url_for('admin_views.admin_home'))
        
    class TargetUser:
        def __init__(self, uid, data):
            self.id = uid
            self.user_name = data.get('user_name')
            self.email = data.get('email')
            self.allowed_off_days = data.get('allowed_off_days', 2)
            self.role_id = data.get('role_id')

    target_user = TargetUser(id, u_doc.to_dict() or {})
    return render_template('admin/admin_user_detail.html', target_user=target_user, user=current_user)

# Route cho phép Admin cập nhật số ngày nghỉ của user
@admin_views.route('/update-off-days/<string:user_id>', methods=['POST'])
@login_required 
def update_off_days(user_id):
    new_limit = request.form.get('allowed_off_days', type=int)
    db = get_db()
    
    u_ref = db.collection('users').document(user_id)
    u_doc = u_ref.get()
    
    if not u_doc.exists:
        flash('Không tìm thấy người dùng!', 'danger')
        return redirect(url_for('admin_views.admin_users'))
        
    user_data = u_doc.to_dict() or {}
    
    if new_limit is not None and new_limit >= 0: # Cho phép chỉnh mức ngày nghỉ hợp lý
        u_ref.update({'allowed_off_days': new_limit})
        
        # Thêm thông báo vào collection cho client đọc
        db.collection('notifications').add({
            'user_id': user_id, # Phải khớp chính xác ID của user được nhận
            'title': "Cập nhật hạn mức ngày nghỉ",
            'message': f"Quản trị viên vừa cập nhật hạn mức ngày nghỉ của bạn thành {new_limit} ngày.",
            'status': 'pending',
            'is_read': False,
            'created_at': SERVER_TIMESTAMP  
        })
        
        try:
            email_subject = "[HỆ THỐNG] Cập nhật hạn mức ngày nghỉ phép"
            email_body = (
                f"Xin chào {user_data.get('user_name')},\n\n"
                f"Quản trị viên vừa cập nhật hạn mức ngày nghỉ phép của bạn thành: {new_limit} ngày.\n\n"
                f"Trân trọng!"
            )
            send_mail_based_on_admin_config(email_subject, [user_data.get('email')], email_body)
        except Exception as e:
            print(f"Lỗi gửi email: {e}")
        
        flash(f'Đã cập nhật số ngày nghỉ cho {user_data.get("user_name")} thành {new_limit} ngày!', 'success')
    else:
        flash('Giá trị ngày nghỉ không hợp lệ!', 'danger')
        
    return redirect(url_for('admin_views.admin_users'))

@admin_views.route('/users')
@login_required
def admin_users():
    if current_user.role_id != 1:
        flash('Bạn không có quyền truy cập!', 'danger')
        return redirect(url_for('admin_views.admin_home'))
    
    db = get_db()
    users_stream = db.collection('users').stream()
    
    class UserObj:
        def __init__(self, uid, data):
            self.id = uid
            self.user_name = data.get('user_name')
            self.email = data.get('email')
            self.allowed_off_days = data.get('allowed_off_days', 2)
            self.role_id = data.get('role_id')

    users = [UserObj(doc.id, doc.to_dict() or {}) for doc in users_stream]
    return render_template('admin/admin_usershift.html', users=users, user=current_user)


@admin_views.route('/client-accounts')
@login_required
def admin_client_accounts():
    if current_user.role_id != 1:
        flash('Bạn không có quyền truy cập trang này!', 'danger')
        return redirect(url_for('admin_views.admin_home'))

    clients = [
        client
        for client in get_users_from_db()
        if str(client.get('role_id')) == '2'
    ]
    return render_template(
        'admin/client_accounts.html',
        clients=clients,
        user=current_user,
    )

CONFIRMED_STATUS_NAME = 'Đã xác nhận'
PENDING_STATUS_NAMES = {'Chờ xác nhận', 'Chờ xác thực'}
WORKING_DAY_CODES = ['T2', 'T3', 'T4', 'T5', 'T6', 'T7', 'CN']


def _resolve_registration_week(reg):
    """Trả về (năm ISO, số tuần) của tuần làm việc mà đơn đăng ký hướng tới."""
    created_at = reg.get('created_at')
    week_year = reg.get('week_year')
    week_number = reg.get('week_number')

    # Đơn cũ có thể thiếu week_year/week_number; đơn luôn gửi trước 1 tuần.
    if (week_year is None or week_number is None) and isinstance(created_at, datetime):
        derived_year, derived_week, _ = (created_at + timedelta(days=7)).isocalendar()
        week_year = derived_year if week_year is None else week_year
        week_number = derived_week if week_number is None else week_number

    try:
        return int(week_year), int(week_number)
    except (TypeError, ValueError):
        return None

@admin_views.route('/history', methods=['GET'])
@login_required
def admin_history():
    if current_user.role_id != 1:
        flash('Bạn không có quyền truy cập trang này!', 'danger')
        return redirect(url_for('admin_views.admin_home'))

    now = datetime.now(pytz.timezone('Asia/Ho_Chi_Minh'))
    selected_month = request.args.get('month', default=now.month, type=int)
    selected_year = request.args.get('year', default=now.year, type=int)
    if selected_month not in range(1, 13):
        selected_month = now.month
    if selected_year < 2000 or selected_year > 2100:
        selected_year = now.year

    page_size = 3
    current_page = max(1, request.args.get('page', default=1, type=int) or 1)
    total_active_personnel = 0
    all_personnel_ids = set()
    all_published_weeks = []
    export_weeks = []
    db = get_db()

    try:
        users_cache = {}
        for u_doc in db.collection('users').stream():
            u_data = u_doc.to_dict() or {}
            raw_name = u_data.get('full_name') or u_data.get('user_name') or u_data.get('username') or 'Không rõ'
            short_name = raw_name.strip().split(' ')[-1] if raw_name else 'Thành viên'
            users_cache[u_doc.id] = {
                'ho_ten': raw_name,
                'ten_rut_gon': short_name,
                'gmail': u_data.get('email', 'Không rõ'),
            }

        all_weeks = build_month_weeks_matrix(selected_year, selected_month)
        week_lookup = {
            (week['week_year'], week['week_number']): week
            for week in all_weeks
        }
        month_week_keys = set(week_lookup)
        today_date = now.date()
        current_week_key = tuple(today_date.isocalendar()[:2])
        next_week_date = today_date + timedelta(days=7)
        next_week_key = tuple(next_week_date.isocalendar()[:2])

        schedule_day_codes = {
            'monday': 'T2', 'tuesday': 'T3', 'wednesday': 'T4',
            'thursday': 'T5', 'friday': 'T6', 'saturday': 'T7',
            'sunday': 'CN',
            't2': 'T2', 't3': 'T3', 't4': 'T4', 't5': 'T5',
            't6': 'T6', 't7': 'T7', 'cn': 'CN',
        }

        # take schedule with status "Published" and only keep the latest one for each week
        published_by_week = {}
        published_stream = db.collection('schedules').where('status', '==', 'Published').stream()
        for schedule_doc in published_stream:
            schedule = schedule_doc.to_dict() or {}
            try:
                week_key = (int(schedule.get('year')), int(schedule.get('week')))
            except (TypeError, ValueError):
                continue
            if week_key not in week_lookup:
                continue

            timestamp_value = schedule.get('updated_at') or schedule.get('created_at')
            try:
                sort_timestamp = timestamp_value.timestamp()
            except (AttributeError, TypeError, ValueError):
                sort_timestamp = 0
            prior = published_by_week.get(week_key)
            if prior is None or sort_timestamp > prior['sort_timestamp']:
                published_by_week[week_key] = {
                    'id': schedule_doc.id,
                    'data': schedule,
                    'sort_timestamp': sort_timestamp,
                }

        for week_key, published in published_by_week.items():
            week = week_lookup[week_key]
            week['is_published'] = True
            week['is_current_week'] = week_key == current_week_key
            week['is_next_week'] = week_key == next_week_key
            week['published_schedule_id'] = published['id']
            daily_schedule = published['data'].get('daily_schedule') or {}

            if not isinstance(daily_schedule, dict):
                continue

            for raw_day, raw_users in daily_schedule.items():
                day_code = schedule_day_codes.get(str(raw_day).strip().lower())
                if not day_code or not isinstance(raw_users, list):
                    continue
                day = next((item for item in week['days'] if item['day_code'] == day_code), None)
                if day is None:
                    continue

                seen_user_ids = set()
                for raw_user in raw_users:
                    if isinstance(raw_user, dict):
                        user_id = str(raw_user.get('id') or '')
                    else:
                        user_id = str(getattr(raw_user, 'id', raw_user) or '')
                    if not user_id or user_id in seen_user_ids:
                        continue
                    seen_user_ids.add(user_id)

                    user_info = users_cache.get(user_id)
                    if user_info is None and isinstance(raw_user, dict):
                        raw_name = raw_user.get('full_name') or raw_user.get('user_name') or raw_user.get('name') or 'Không rõ'
                        user_info = {
                            'ho_ten': raw_name,
                            'ten_rut_gon': raw_user.get('ten_rut_gon') or raw_name.strip().split(' ')[-1],
                            'gmail': raw_user.get('email', 'Không rõ'),
                        }
                    if user_info is None:
                        user_info = {
                            'ho_ten': 'Không rõ',
                            'ten_rut_gon': 'Thành viên',
                            'gmail': 'Không rõ',
                        }

                    day['personnel'].append({
                        'id': user_id,
                        'ho_ten': user_info['ho_ten'],
                        'ten_rut_gon': user_info['ten_rut_gon'],
                        'gmail': user_info['gmail'],
                        'status_name': 'Published',
                        'status_badge_class': 'badge-status-success',
                        'has_pending_change': False,
                    })
                    week['total_slots'] += 1
                    all_personnel_ids.add(user_id)

        for week in all_weeks:
            week['empty_days_count'] = sum(1 for day in week['days'] if not day['personnel'])

        all_published_weeks = [week for week in all_weeks if week.get('is_published')]
        pinned_week_order = {
            current_week_key: 0,
            next_week_key: 1,
        }
        all_published_weeks.sort(
            key=lambda week: (
                pinned_week_order.get((week['week_year'], week['week_number']), 2),
                -week['week_year'],
                -week['week_number'],
            )
        )
        export_weeks = [
            week for week in all_published_weeks
            if (week['week_year'], week['week_number']) in month_week_keys
        ]
        total_active_personnel = sum(week['total_slots'] for week in all_published_weeks)
        

    except Exception as e:
        print(f'Lỗi tải lịch sử lịch đã công bố: {e}')
        all_published_weeks = []
        export_weeks = []
        total_active_personnel = 0
        all_personnel_ids = set()

    if request.args.get("export") == "xlsx":
        return export_history_xlsx(export_weeks, selected_month, selected_year)

    total_weeks = len(all_published_weeks)
    total_pages = max(1, (total_weeks + page_size - 1) // page_size)
    current_page = min(current_page, total_pages)
    page_start = (current_page - 1) * page_size
    weeks_data = all_published_weeks[page_start:page_start + page_size]

    return render_template(
        'admin/admin_history.html',
        weeks_data=weeks_data,
        all_weeks_for_export=export_weeks,
        total_weeks=total_weeks,
        current_page=current_page,
        total_pages=total_pages,
        page_size=page_size,
        selected_month=selected_month,
        selected_year=selected_year,
        total_active_personnel=total_active_personnel,
        total_unique_personnel=len(all_personnel_ids),
        user=current_user,
    )
def build_month_weeks_matrix(year, month):
    cal = calendar.Calendar(firstweekday=0)
    month_days = cal.monthdatescalendar(year, month)
    
    weeks = []
    day_codes = ["T2", "T3", "T4", "T5", "T6", "T7", "CN"]
    day_names = ["Thứ 2", "Thứ 3", "Thứ 4", "Thứ 5", "Thứ 6", "Thứ 7", "Chủ Nhật"]
    
    today = datetime.now().date()
    
    for week_idx, week_dates in enumerate(month_days, start=1):
        monday = week_dates[0]
        sunday = week_dates[-1]
        week_year, week_number, _ = monday.isocalendar()

        days_struct = []
        for i, d in enumerate(week_dates):
            days_struct.append({
                'day_code': day_codes[i],
                'day_name': day_names[i],
                'date_str': d.strftime('%d/%m'),
                'full_date': d.strftime('%Y-%m-%d'),
                'is_current_month': (d.month == month),
                'is_today': (d == today),
                'personnel': []
            })
            
        weeks.append({
            'week_year': week_year,
            'week_number': week_number,
            'week_index': week_idx,
            'date_range_label': f"Tuần {week_idx} (Tháng {month})",
            'start_date': monday.strftime('%d/%m/%Y'),
            'end_date': sunday.strftime('%d/%m/%Y'),
            'days': days_struct,
            'total_slots': 0,
            'empty_days_count': 0,
            'raw_registrations': []
        })
    return weeks

@admin_views.route('/export-excel', methods=['GET'])
@login_required
def export_excel():
    if current_user.role_id != 1:
        flash('Bạn không có quyền thực hiện thao tác này!', 'danger')
        return redirect(url_for('admin_views.admin_home'))
         
    selected_month = request.args.get('month', default=None, type=int)
    selected_year = request.args.get('year', default=None, type=int)
    
    db = get_db()
    regs_stream = db.collection('registrations').stream()
    
    data_list = []
    for reg_doc in regs_stream:
        reg = reg_doc.to_dict() or {}
        created_at_dt = reg.get('created_at')
        if isinstance(created_at_dt, datetime):
            if selected_month and created_at_dt.month != selected_month:
                continue
            if selected_year and created_at_dt.year != selected_year:
                continue
        
        user_id = reg.get('user_id')
        user_name = "Không rõ"
        if user_id:
            u_doc = db.collection('users').document(str(user_id)).get()
            if u_doc.exists:
                u_data = u_doc.to_dict() or {}
                user_name = u_data.get('full_name') or u_data.get('user_name', 'Không rõ')
                
        data_list.append({
            "Họ và tên": user_name,
            "Ca trực": reg.get('session', '--'),
            "Ngày làm việc thực tế": get_working_days(reg.get('selected_days', '')),
            "Ngày đăng ký": created_at_dt.strftime('%d/%m/%Y %H:%M') if isinstance(created_at_dt, datetime) else '--'
        })
        
    df = pd.DataFrame(data_list)
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        df.to_excel(writer, index=False, sheet_name='LichSuTruc')
    output.seek(0)
    
    return send_file(
        output,
        mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        as_attachment=True,
        download_name=f'LichSuTruc_{datetime.now().strftime("%Y%m%d_%H%M%S")}.xlsx'
    )
@admin_views.route(
    '/client-accounts/<string:user_id>/delete',
    methods=['POST'],
)
@login_required
def delete_client_account(user_id: str):
    if current_user.role_id != 1:
        flash('Bạn không có quyền thực hiện thao tác này!', 'danger')
        return redirect(url_for('admin_views.admin_home'))

    user_ref = db.collection('users').document(user_id)
    user_doc = cast(DocumentSnapshot, user_ref.get())

    if not user_doc.exists:
        flash('Không tìm thấy tài khoản client!', 'danger')
        return redirect(url_for('admin_views.admin_client_accounts'))

    user_data = user_doc.to_dict() or {}

    # Chỉ cho phép xóa tài khoản client, không xóa tài khoản admin
    if user_data.get('role_id') != 2:
        flash('Chỉ có thể xóa tài khoản client.', 'danger')
        return redirect(url_for('admin_views.admin_client_accounts'))

    user_ref.delete()
    clear_universal_cache()

    flash(
        f"Đã xóa tài khoản '{user_data.get('user_name', user_id)}'.",
        'success',
    )
    return redirect(url_for('admin_views.admin_client_accounts'))


def export_history_xlsx(weeks, month, year):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.table import Table, TableStyleInfo

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "LichSuTruc"
    headers = ["TUẦN", "THỨ", "NGÀY", "TÊN GỌI", "HỌ VÀ TÊN", "TRẠNG THÁI"]
    row = 1
    for week in weeks:
        label = f"Tuần {week['week_number']}/{week['week_year']}"
        sheet.merge_cells(start_row=row, start_column=1, end_row=row, end_column=6)
        title = sheet.cell(row, 1, label)
        title.font = Font(bold=True, color="FFFFFF", size=13)
        title.fill = PatternFill("solid", fgColor="1E3A8A")
        title.alignment = Alignment(vertical="center", indent=1)
        sheet.row_dimensions[row].height = 27
        row += 1
        header_row = row
        for col, header in enumerate(headers, 1):
            sheet.cell(row, col, header)
        row += 1
        for day in week.get("days", []):
            for person in day.get("personnel") or [None]:
                values = [
                    label, day.get("day_name", ""),
                    datetime.strptime(day["full_date"], "%Y-%m-%d").date(),
                    (person.get("ten_rut_gon") or person.get("ho_ten") or "") if person else "(Trống lịch)",
                    person.get("ho_ten", "") if person else "--",
                    person.get("status_name", "Published") if person else "Published",
                ]
                for col, value in enumerate(values, 1):
                    cell = sheet.cell(row, col, value)
                    if isinstance(value, str):
                        cell.data_type = "s"
                    cell.alignment = Alignment(vertical="center")
                sheet.cell(row, 3).number_format = "dd/mm/yyyy"
                sheet.row_dimensions[row].height = 20
                row += 1
        if row > header_row + 1:
            table = Table(
                displayName=f"Week_{week['week_year']}_{week['week_number']}",
                ref=f"A{header_row}:F{row - 1}",
            )
            table.tableStyleInfo = TableStyleInfo(
                name="TableStyleMedium2", showRowStripes=True,
                showFirstColumn=False, showLastColumn=False, showColumnStripes=False,
            )
            sheet.add_table(table)
        sheet.row_dimensions[row].height = 12
        sheet.row_dimensions[row + 1].height = 12
        row += 2
    if not weeks:
        sheet.append(["Chưa có lịch trực trong tháng đã chọn"])
    for index, width in enumerate((19, 15, 16, 22, 38, 20), start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    output = io.BytesIO()
    workbook.save(output)
    output.seek(0)
    return send_file(
        output,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name=f"LichSuTruc_{year}_{month:02d}.xlsx",
    )
