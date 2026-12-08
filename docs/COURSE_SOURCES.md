# Sample Programmes, Course Sources & Student Import

Within the scope confirmed by the user, one sample programme was selected for each of the seven departments, with three courses added per programme. These are provided to demonstrate booking associations and permission scoping, **and do not represent an entire faculty, a complete degree curriculum, or actual student module registrations**. Courses and programmes have a many-to-many relationship; access control relies on explicit programme associations rather than guessing from course code prefixes.

## Official Sources

All module pages below use the University of Warwick **2026/27** academic year edition. Programme codes in the table are custom system identifiers; course codes retain existing base codes such as `WM9QE`, whereas the `-15` / `-30` suffixes in the official URLs denote CATS credit values.

| Department / System Programme Code | Sample Programme | Course & Official Module Page | Role in Selected Programme |
| --- | --- | --- | --- |
| CS / `CS-BSC` | Computer Science BSc | [CS118 · Programming for Computer Scientists](https://courses.warwick.ac.uk/modules/2026/CS118-15) | Year 1 core |
| CS / `CS-BSC` | Same as above | [CS126 · Design of Information Structures](https://courses.warwick.ac.uk/modules/2026/CS126-15) | Year 1 core |
| CS / `CS-BSC` | Same as above | [CS130 · Discrete Mathematics for Computer Scientists](https://courses.warwick.ac.uk/modules/2026/CS130-15) | Year 1 core |
| ENG / `ENG-BENG` | Mechanical Engineering BEng | [ES190 · Dynamics and Thermodynamics](https://courses.warwick.ac.uk/modules/2026/ES190-15) | Year 1 core |
| ENG / `ENG-BENG` | Same as above | [ES191 · Electrical and Electronic Circuits](https://courses.warwick.ac.uk/modules/2026/ES191-15) | Year 1 core |
| ENG / `ENG-BENG` | Same as above | [ES192 · Engineering Design](https://courses.warwick.ac.uk/modules/2026/ES192-15) | Year 1 core |
| MATH / `MATH-BSC` | Mathematics BSc | [MA132 · Foundations](https://courses.warwick.ac.uk/modules/2026/MA132-10) | Year 1 core |
| MATH / `MATH-BSC` | Same as above | [MA141 · Analysis 1](https://courses.warwick.ac.uk/modules/2026/MA141-10) | Year 1 core |
| MATH / `MATH-BSC` | Same as above | [MA151 · Algebra 1](https://courses.warwick.ac.uk/modules/2026/MA151-10) | Year 1 core |
| CHEM / `CHEM-BSC` | Chemistry BSc | [CH164 · Atoms and Molecules](https://courses.warwick.ac.uk/modules/2026/CH164-15) | Year 1 core |
| CHEM / `CHEM-BSC` | Same as above | [CH165 · Chemical Change](https://courses.warwick.ac.uk/modules/2026/CH165-15) | Year 1 core |
| CHEM / `CHEM-BSC` | Same as above | [CH167 · Carbon and the Chemistry of Life](https://courses.warwick.ac.uk/modules/2026/CH167-15) | Year 1 core |
| PHYS / `PHYS-BSC` | Physics BSc | [PX152 · Physics Laboratory](https://courses.warwick.ac.uk/modules/2026/PX152-30) | Year 1 core |
| PHYS / `PHYS-BSC` | Same as above | [PX155 · Classical Mechanics & Special Relativity](https://courses.warwick.ac.uk/modules/2026/PX155-10) | Year 1 core |
| PHYS / `PHYS-BSC` | Same as above | [PX157 · Electricity and Magnetism](https://courses.warwick.ac.uk/modules/2026/PX157-10) | Year 1 core |
| WMG / `WMG-AAI-MSC` | Applied Artificial Intelligence MSc | [WM9QE · Applied Statistics for Artificial Intelligence](https://courses.warwick.ac.uk/modules/2026/WM9QE-15) | Core |
| WMG / `WMG-AAI-MSC` | Same as above | [WM9QF · Programming for Artificial Intelligence](https://courses.warwick.ac.uk/modules/2026/WM9QF-15) | Core |
| WMG / `WMG-AAI-MSC` | Same as above | [WM9QG · Fundamentals of Artificial Intelligence and Data Mining](https://courses.warwick.ac.uk/modules/2026/WM9QG-15) | Core |
| BUSINESS / `BUSINESS-BSC` | Management BSc | [IB148 · Principles of Marketing](https://courses.warwick.ac.uk/modules/2026/IB148-15) | Year 1 core |
| BUSINESS / `BUSINESS-BSC` | Same as above | [IB147 · Management of Global Risks](https://courses.warwick.ac.uk/modules/2026/IB147-15) | Year 1 optional |
| BUSINESS / `BUSINESS-BSC` | Same as above | [IB233 · Financial Reporting 1](https://courses.warwick.ac.uk/modules/2026/IB233-15) | Year 2 optional |

Programme associations also reference:

- [CS 2026/27 Year 1 Course Structure](https://warwick.ac.uk/fac/sci/dcs/teaching/courses/common1-2627/).
- [Mechanical Engineering Degree Overview](https://warwick.ac.uk/fac/sci/eng/undergraduate/mechanical_engineering/).
- [Mathematics G100 Year 1 Course Specifications](https://warwick.ac.uk/fac/sci/maths/currentstudents/ughandbook/course-specifications/g100-year-1/).
- [Applied Artificial Intelligence MSc Overview](https://warwick.ac.uk/fac/sci/wmg/study/masters-degrees/applied-artificial-intelligence/). Although that overview page currently reflects a later entry year, this project remains fixed to the 2026/27 module editions listed above.
- Corresponding programmes and core/optional statuses for CHEM, PHYS, and BUSINESS can be verified under the **Courses** section of each module page. BUSINESS uses the 2026/27 **Management BSc (N20B)** title; do not substitute the later "Business & Management" title for this academic year.

These optional modules simply represent modules eligible to be associated with the sample programme—they do not imply that every student on the programme has enrolled in them. If individual module enrolment tracking is required in the future, an additional student-module registration layer will need to be added.

## Updating an Existing Database

From the project root, run the following commands using the Python environment with project dependencies installed:

```powershell
python manage.py migrate
python manage.py load_course_catalogue --assign-demo-users
```

The loader is idempotent and safe to re-run: it adds missing catalogue entries, populates module source links, and establishes programme associations while preserving existing names, active statuses, account passwords, and bookings. If an existing programme with the same code belongs to a different department, the entire load transaction rolls back and reports an error.

`--assign-demo-users` assigns sample programmes **only** to the demo student accounts (`student-cs`, `student-eng`, `student-math`, `student-chem`, `student-phys`, `student-wmg`, `student-business`) whose **programme is currently empty, whose department matches, and whose email address still uses `<school_id>@campus.demo`**. It never bulk-guesses programmes for real students across an entire department. Other students must be assigned a programme by an admin on the account management page or via an explicit programme code during CSV import. Omit this flag to load only the course catalogue.

Fresh, empty development databases can still use `python manage.py seed_demo`, which now also generates the seven programmes and 21 sample courses. Do not run `seed_demo` again once a database already contains data.

## Bulk Student Creation

Regular students do not have a public self-registration portal; admins can create accounts individually via the management UI, or maintainers with server CLI access can bulk-import them via CSV.

1. Copy and edit `scripts/students.example.csv`. Save it as a UTF-8 CSV with one student per row. Five required columns: `school_id,user_name,email_address,department_code,programme_code`; optional column: `card_id`. University IDs may use strings such as `u5839963`, and both IDs and email addresses are normalised to lowercase; do not include passwords in the CSV.
2. Validate the file first from the project root:

   ```powershell
   python manage.py import_students scripts/students.example.csv --dry-run
   ```

3. Once validation passes, run the actual import; the output filename must not already exist. The `data` directory shown below is created by the project runtime environment:

   ```powershell
   python manage.py import_students scripts/students.example.csv --credentials-output data/student-credentials-20261204.csv
   ```

The import creates new student accounts only and never overwrites existing ones; if any department, programme, username, email address, card ID, or row fails validation, the entire batch is aborted without importing. Existing email addresses are checked via a database blind index and cannot bypass duplicate detection using different letter casing. When `card_id` is omitted, `CARD-<school_id>` is generated for the current simulated card-reader workflow; provide real card identifiers when integrating physical access-control hardware.

Each student receives a unique random temporary password (24 characters long) written exclusively to the specified credentials CSV; passwords are never printed to the terminal or recorded in audit logs. The file is created exclusively with `0600` permissions on POSIX systems; on Windows, inherited permissions are removed and access is granted solely to the current user before any passwords are written, aborting the import if permission hardening fails. Keep the credentials file in a restricted directory, distribute credentials individually to each student, retain or purge the file according to institutional procedures after distribution, and never commit it to version control. Students must change their password upon first sign-in.

`--dry-run` generates no passwords, writes no accounts, and creates no credentials file. A single import is capped at 10,000 rows / 10 MiB; `--batch-size 200` adjusts internal processing chunk sizes (range: 1–1,000), while the entire file executes within a single database transaction. Normal exceptions roll back created accounts and delete the newly generated credentials file; if the process is forcefully killed or loses power, inspect the database and any leftover credentials file before deciding whether to retry.