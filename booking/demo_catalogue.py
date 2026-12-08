"""Sample program catalog for 2026/27, verified against the official website; displayed for reference only—does not represent actual course enrollment records."""

from django.core.exceptions import ValidationError
from django.db import transaction

from .models import Course, Department, Programme, User

ACADEMIC_YEAR = "2026/27"
MODULE_ROOT = "https://courses.warwick.ac.uk/modules/2026/"
DEPARTMENT_NAMES = {
    "CS": "Computer Science",
    "ENG": "Engineering",
    "MATH": "Mathematics",
    "CHEM": "Chemistry",
    "PHYS": "Physics",
    "WMG": "Warwick Manufacturing Group",
    "BUSINESS": "Warwick Business School",
}

# Module codes use the project’s existing base codes; credit suffixes are reserved exclusively for URLs from official sources.
CATALOGUE = (
    {
        "department": "CS", "code": "CS-BSC", "name": "Computer Science BSc",
        "source_url": "https://warwick.ac.uk/fac/sci/dcs/teaching/courses/common1-2627/",
        "modules": (
            ("CS118", "Programming for Computer Scientists", "CS118-15", "Year 1 core"),
            ("CS126", "Design of Information Structures", "CS126-15", "Year 1 core"),
            ("CS130", "Discrete Mathematics for Computer Scientists", "CS130-15", "Year 1 core"),
        ),
    },
    {
        "department": "ENG", "code": "ENG-BENG", "name": "Mechanical Engineering BEng",
        "source_url": "https://warwick.ac.uk/fac/sci/eng/undergraduate/mechanical_engineering/",
        "modules": (
            ("ES190", "Dynamics and Thermodynamics", "ES190-15", "Year 1 core"),
            ("ES191", "Electrical and Electronic Circuits", "ES191-15", "Year 1 core"),
            ("ES192", "Engineering Design", "ES192-15", "Year 1 core"),
        ),
    },
    {
        "department": "MATH", "code": "MATH-BSC", "name": "Mathematics BSc",
        "source_url": "https://warwick.ac.uk/fac/sci/maths/currentstudents/ughandbook/course-specifications/g100-year-1/",
        "modules": (
            ("MA132", "Foundations", "MA132-10", "Year 1 core"),
            ("MA141", "Analysis 1", "MA141-10", "Year 1 core"),
            ("MA151", "Algebra 1", "MA151-10", "Year 1 core"),
        ),
    },
    {
        "department": "CHEM", "code": "CHEM-BSC", "name": "Chemistry BSc",
        "source_url": MODULE_ROOT + "CH164-15",
        "modules": (
            ("CH164", "Atoms and Molecules", "CH164-15", "Year 1 core"),
            ("CH165", "Chemical Change", "CH165-15", "Year 1 core"),
            ("CH167", "Carbon and the Chemistry of Life", "CH167-15", "Year 1 core"),
        ),
    },
    {
        "department": "PHYS", "code": "PHYS-BSC", "name": "Physics BSc",
        "source_url": MODULE_ROOT + "PX152-30",
        "modules": (
            ("PX152", "Physics Laboratory", "PX152-30", "Year 1 core"),
            ("PX155", "Classical Mechanics & Special Relativity", "PX155-10", "Year 1 core"),
            ("PX157", "Electricity and Magnetism", "PX157-10", "Year 1 core"),
        ),
    },
    {
        "department": "WMG", "code": "WMG-AAI-MSC", "name": "Applied Artificial Intelligence MSc",
        "source_url": "https://warwick.ac.uk/fac/sci/wmg/study/masters-degrees/applied-artificial-intelligence/",
        "modules": (
            ("WM9QE", "Applied Statistics for Artificial Intelligence", "WM9QE-15", "Core"),
            ("WM9QF", "Programming for Artificial Intelligence", "WM9QF-15", "Core"),
            ("WM9QG", "Fundamentals of Artificial Intelligence and Data Mining", "WM9QG-15", "Core"),
        ),
    },
    {
        "department": "BUSINESS", "code": "BUSINESS-BSC", "name": "Management BSc",
        "source_url": MODULE_ROOT + "IB148-15",
        "modules": (
            ("IB148", "Principles of Marketing", "IB148-15", "Year 1 core"),
            ("IB147", "Management of Global Risks", "IB147-15", "Year 1 optional"),
            ("IB233", "Financial Reporting 1", "IB233-15", "Year 2 optional"),
        ),
    },
)


@transaction.atomic
def load_catalogue(*, assign_demo_users=False):
    """Only complete the directory and associations; do not alter existing names, activation status, passwords, or the majors of actual students."""
    counts = {"departments_created": 0, "programmes_created": 0, "courses_created": 0, "demo_users_assigned": 0}
    programmes = {}
    for entry in CATALOGUE:
        department, created = Department.objects.get_or_create(
            code=entry["department"], defaults={"name": DEPARTMENT_NAMES[entry["department"]]}
        )
        counts["departments_created"] += created
        programme, created = Programme.objects.get_or_create(
            code=entry["code"],
            defaults={
                "name": entry["name"], "department": department,
                "academic_year": ACADEMIC_YEAR, "source_url": entry["source_url"],
            },
        )
        if programme.department_id != department.pk:
            raise ValidationError(f"Programme {entry['code']} already belongs to another department.")
        counts["programmes_created"] += created
        programmes[entry["department"]] = programme
        for code, title, source_code, _kind in entry["modules"]:
            course, created = Course.objects.get_or_create(
                code=code,
                defaults={"name": title, "academic_year": ACADEMIC_YEAR, "source_url": MODULE_ROOT + source_code},
            )
            counts["courses_created"] += created
            # For the two WMG courses from the previous version, the existing codes and titles are retained; only the source information and disciplinary affiliations have been added.
            fields = []
            if not course.source_url:
                course.source_url = MODULE_ROOT + source_code
                fields.append("source_url")
            if not course.academic_year:
                course.academic_year = ACADEMIC_YEAR
                fields.append("academic_year")
            if fields:
                course.save(update_fields=fields)
            course.programmes.add(programme)
        if assign_demo_users and programme.is_active:
            username = f"student-{entry['department'].lower()}"
            for user in User.objects.select_for_update().filter(
                username=username, role="STUDENT", department=department, programme__isnull=True
            ):
                # Accounts with the same name—whether real or custom—are not automatically treated as demo accounts.
                if user.email != f"{username}@campus.demo":
                    continue
                user.programme = programme
                user.version += 1
                user.save(update_fields=["programme", "version"])
                counts["demo_users_assigned"] += 1
    return programmes, counts
