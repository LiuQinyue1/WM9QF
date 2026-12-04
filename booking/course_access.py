"""课程目录与预约关联共用同一权限范围，不依赖前端过滤。"""

from .models import Course, Programme


def visible_programmes(user):
    items = Programme.objects.select_related("department")
    if user.role == "ADMIN":
        return items
    items = items.filter(is_active=True)
    if user.programme_id:
        return items.filter(pk=user.programme_id, department_id=user.department_id)
    if user.role == "TEACHER" and user.department_id:
        return items.filter(department_id=user.department_id)
    return items.none()


def visible_courses(user):
    items = Course.objects.prefetch_related("programmes").order_by("code", "id")
    if user.role == "ADMIN":
        return items
    # 学生必须有专业，教师没有指定专业时使用自己院系的课程目录。
    if user.role not in {"STUDENT", "TEACHER"}:
        return items.none()
    return items.filter(is_active=True, programmes__in=visible_programmes(user)).distinct()


def programme_data(item):
    return {
        "programme_id": item.pk,
        "programme_code": item.code,
        "programme_name": item.name,
        "department_id": item.department_id,
        "is_active": item.is_active,
        "academic_year": item.academic_year,
    }
