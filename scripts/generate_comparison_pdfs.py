"""Create two synthetic, parser-verified CIS curriculum upload fixtures."""
from pathlib import Path
import json
import re
import sys
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, PageBreak, HRFlowable
import pymupdf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
from app.ingestion.extractor import CurriculumDocumentExtractor

OUTPUT = ROOT / 'output/pdf'
PREVIEW = ROOT / 'tmp/pdfs'

# Same eight-course, 32-credit scope; content and practical depth differ.
MODERN = [
('Programming and Mathematical Foundations', [
 ('Python Programming and Problem Solving', 'Python variables, control flow, functions, collections, exceptions and file handling. Students implement modular programs with type annotations, logging and reproducible virtual environments.'),
 ('Discrete Mathematics and Probability', 'Sets, relations, propositional logic, mathematical induction, combinatorics and graph foundations. Probability distributions, conditional probability, vectors and matrices support later algorithm and machine learning courses.'),
 ('Software Construction and Testing', 'Git version control, branching, code review, unit testing with pytest, test-driven development and debugging. Students test boundary conditions and document reusable modules.'),
 ('Programming Laboratory', 'Build a Python data-processing application using validated inputs and structured files. Submit source code, automated tests, a dependency manifest and a short explanation of runtime and memory use.')],
 ['Implement and test modular Python programs for unfamiliar problems.', 'Apply discrete mathematics, probability and linear algebra to computational tasks.']),
('Data Structures and Algorithm Design', [
 ('Complexity and Linear Structures', 'Asymptotic analysis using Big-O, time-space trade-offs and amortized complexity. Implement arrays, linked lists, stacks, queues and hash tables; justify structure selection with measured workloads.'),
 ('Trees and Graph Algorithms', 'Binary search trees, balanced trees, heaps and priority queues. Graph representations, breadth-first search, depth-first search, topological sorting, shortest paths and minimum spanning trees.'),
 ('Algorithm Design Strategies', 'Divide-and-conquer, greedy algorithms, dynamic programming and backtracking. Compare optimality conditions and introduce tractability, NP-completeness and approximation through worked examples.'),
 ('Algorithms Laboratory', 'Implement a route planner and a scheduling solver. Use correctness tests, adversarial inputs and benchmark datasets to compare algorithms and explain performance.')],
 ['Design algorithms and justify correctness and computational complexity.', 'Evaluate alternative data structures using tests and reproducible benchmarks.']),
('Database Systems and Modern Data Engineering', [
 ('Relational Design and SQL', 'Entity-relationship modelling, relational algebra, functional dependencies and normalization through BCNF. Implement SQL joins, aggregation, nested queries, constraints and transactions in PostgreSQL.'),
 ('Transactions and Distributed Storage', 'ACID properties, isolation levels, concurrency control, indexes and query plans. Compare replication, partitioning, distributed databases and consistency trade-offs; introduce NoSQL document stores.'),
 ('Data Pipelines and Vector Databases', 'Build validated ETL pipelines with schema checks and data-quality monitoring. Store embeddings in PostgreSQL with pgvector; compare cosine similarity, approximate nearest neighbours and vector indexing.'),
 ('Database Laboratory', 'Design a transactional application and a document-retrieval service. Measure query latency and retrieval quality, test backup and restore, and enforce role-based access to sensitive records.')],
 ['Design and evaluate relational and distributed storage for application requirements.', 'Implement tested data pipelines and vector retrieval with explicit quality metrics.']),
('Operating Systems, Networks and Distributed Systems', [
 ('Processes and Concurrency', 'Process and thread models, scheduling, synchronization, race conditions and deadlocks. Write concurrent programs and evaluate lock contention and resource ownership.'),
 ('Memory, Storage and Linux', 'Virtual memory, paging, file systems, permissions and Linux process tools. Diagnose resource usage and automate operational tasks using shell scripts and structured logs.'),
 ('Computer Networks and Secure Transport', 'TCP/IP, subnetting, routing, DNS, HTTP and TLS. Analyze packet traces, implement socket communication and explain authentication and encryption boundaries.'),
 ('Distributed Systems Laboratory', 'Build a replicated service with timeouts, retries and idempotency. Investigate partial failures, consistency, message queues, observability and recovery through fault-injection exercises.')],
 ['Analyze concurrency, memory and network behaviour using practical measurements.', 'Design resilient distributed services and evaluate their failure modes.']),
('Software Engineering and Full Stack Development', [
 ('Requirements and Architecture', 'User research, requirements traceability, UML, design patterns, SOLID principles and architectural trade-offs. Apply agile planning and peer review to a team project.'),
 ('Modern Web Interfaces', 'HTML, CSS, JavaScript, TypeScript and React components. Implement accessible interfaces, state management, form validation and error states; evaluate usability with representative users.'),
 ('Backend APIs and Application Security', 'Develop FastAPI REST APIs with typed validation, PostgreSQL integration, pagination and documented contracts. Implement authentication, authorization, input validation and secure handling of secrets.'),
 ('Quality Engineering Laboratory', 'Create unit, integration and end-to-end tests with pytest and browser testing. Measure test coverage, profile performance and build a GitHub Actions CI pipeline with automated checks.')],
 ['Deliver an accessible full stack application with documented, tested API contracts.', 'Evaluate software quality, security and maintainability through team review and automated checks.']),
('Cloud Computing, DevOps and Cybersecurity', [
 ('Cloud Architecture and Infrastructure', 'Virtual machines, networking, storage, IAM and managed services on AWS or GCP. Use infrastructure as code, least privilege, cost estimation and reproducible environment configuration.'),
 ('Containers and Orchestration', 'Docker images, container isolation, registries and Kubernetes deployments. Configure health probes, services, resource limits, scaling and rollback; compare microservices with simpler deployment models.'),
 ('Delivery and Operations', 'CI/CD pipelines, automated testing, artifact management and staged releases. Build metrics, logs and alerts, define service objectives, and rehearse incident response and disaster recovery.'),
 ('Security Laboratory', 'Perform threat modelling, dependency scanning and controlled web security tests. Apply OWASP-oriented secure coding, encryption, secrets management, audit logging and backup recovery to a deployed application.')],
 ['Deploy and operate a containerized application using reproducible infrastructure and delivery pipelines.', 'Evaluate security risks, operational reliability and recovery using documented experiments.']),
('Machine Learning, Generative AI and Agentic Systems', [
 ('Machine Learning Foundations and Evaluation', 'Supervised and unsupervised learning, regression, classification, clustering and neural networks. Apply train-validation-test splits, cross-validation, suitable metrics, leakage checks and reproducible experiments.'),
 ('Deep Learning and Large Language Models', 'Backpropagation, attention, transformers, tokenization and embeddings. Compare prompting, fine-tuning and inference approaches; evaluate output quality, cost, latency, bias and privacy.'),
 ('Retrieval-Augmented Generation', 'Document ingestion, chunking, vector databases, hybrid retrieval, reranking and citations. Build RAG with pgvector and evaluate retrieval precision, groundedness and unsupported answers using a held-out dataset.'),
 ('Multi-Agent Systems Laboratory', 'Implement LangGraph agents with structured state, parallel tasks, bounded tool use and MCP-style tool interfaces. Test prompt injection, permissions, retries, checkpoints and human approval; evaluate failures and model outputs.')],
 ['Evaluate machine learning and RAG systems using reproducible datasets and defensible metrics.', 'Implement and test a multi-agent application with bounded autonomy, evidence references and human oversight.']),
('Integrated Engineering Capstone and Professional Practice', [
 ('Problem Definition and Responsible Design', 'Define a stakeholder problem, measurable requirements and acceptance criteria. Assess accessibility, privacy, fairness, sustainability, intellectual property and the limitations of proposed automation.'),
 ('Implementation and Integration', 'Integrate a React and TypeScript interface, FastAPI services, PostgreSQL storage and an evaluated AI or data component. Use Git review, API contracts, automated tests and documented architectural decisions.'),
 ('Deployment, Evaluation and Maintenance', 'Deploy with Docker and a CI/CD pipeline. Evaluate functionality, security, load, accessibility, retrieval or model quality, and operational cost; demonstrate monitoring, rollback and backup recovery.'),
 ('Demonstration and Technical Communication', 'Submit a working repository, reproducible setup, test evidence, source references and maintenance notes. Demonstrate failure handling to a review panel and explain trade-offs, unresolved risks and individual contributions.')],
 ['Deliver and evaluate an integrated system against stakeholder acceptance criteria.', 'Defend technical and ethical decisions using test evidence and clear professional communication.']),
]

FOUNDATIONAL = [
('Introduction to Computer Programming', [
 ('Computer Fundamentals', 'Characteristics of computers, generations of hardware, input and output devices, number systems and basic terminology. Classroom teaching emphasizes definitions and short written answers.'),
 ('Introductory C Language', 'Variables, constants, arithmetic operators, input statements and formatted output. Students trace simple expressions and reproduce programs demonstrated by the instructor.'),
 ('Control Statements', 'If statements, switch statements, for loops and while loops. Exercises use multiplication tables, integer sums and simple pattern printing.'),
 ('Arrays and Functions', 'One-dimensional arrays, character arrays and basic function calls. Assessment consists of handwritten programs and a final written examination.')],
 ['Describe basic computer components and C language syntax.', 'Write short programs for familiar classroom examples.']),
('Elementary Data Structures', [
 ('Arrays and Lists', 'Array representation, sequential access and elementary singly linked lists. Students memorize insertion and deletion procedures using fixed examples.'),
 ('Stacks and Queues', 'Definitions of stacks and queues, basic operations and standard classroom applications. Worked exercises focus on reproducing diagrams and operation sequences.'),
 ('Basic Searching and Sorting', 'Linear search, binary search, bubble sort and selection sort. Procedures are explained using small lists of integers.'),
 ('Introduction to Trees', 'Binary tree terminology and simple traversal illustrations. Assessment asks students to define terms and trace supplied trees by hand.')],
 ['Recall common data structures and their basic operations.', 'Trace introductory searching and sorting procedures.']),
('Introduction to Database Management', [
 ('Database Terminology', 'Data, information, records, files and the purpose of a database management system. Discuss a simple student-record example.'),
 ('Relational Tables', 'Tables, rows, columns, primary keys and elementary entity-relationship diagrams. Students draw small schemas on paper.'),
 ('Basic SQL Statements', 'Create a table, insert sample rows, retrieve records and update single values. Queries are limited to one table with simple conditions.'),
 ('Normalization Overview', 'Definitions of first, second and third normal forms. Students reproduce a small normalization example in the written examination.')],
 ['Describe relational database terminology and elementary table structures.', 'Write basic single-table SQL statements.']),
('Computer Systems and Communication Basics', [
 ('Operating System Overview', 'Purpose of an operating system, batch processing and basic process terminology. Instruction consists of lectures and textbook diagrams.'),
 ('Scheduling Illustrations', 'First-come-first-served scheduling and simple round-robin examples. Students calculate waiting times for small supplied process lists.'),
 ('Memory and Files', 'Primary memory, secondary storage, file names and directory organization. Explain memory allocation using simplified diagrams.'),
 ('Network Fundamentals', 'LAN and WAN terminology, common topologies and an introduction to the OSI layers. Assessment uses definitions, labelled diagrams and comparisons of network types.')],
 ['Explain introductory operating system concepts using standard diagrams.', 'Describe common network types and the layered communication model.']),
('Traditional Software Development and Web Pages', [
 ('Software Life Cycle', 'Waterfall stages, feasibility study, basic requirements documents and textbook descriptions of development activities. Students reproduce the standard stage diagram.'),
 ('Design Documentation', 'Flowcharts, structure charts and basic data-flow diagrams. Written assignments describe a small library-record application.'),
 ('Static Web Pages', 'HTML headings, paragraphs, lists, images and links. CSS is introduced for text colour and simple page formatting.'),
 ('Manual Checking', 'Manually inspect a few example inputs and compare results with expected values. Assessment consists of a static page printout and a written life-cycle examination.')],
 ['Describe the waterfall process and prepare elementary design diagrams.', 'Create simple static pages using basic HTML and CSS.']),
('Computer Centre Administration', [
 ('Desktop Setup', 'Manual installation of a desktop operating system and standard office applications. Identify common peripheral devices and installation steps.'),
 ('Local File Organization', 'Folder naming, file copying, removable storage and routine disk cleanup. Students document a checklist for a small computer laboratory.'),
 ('User Support Procedures', 'Basic troubleshooting of keyboard, display and printer issues. Practice recording a support request and following an instructor-supplied procedure.'),
 ('Routine Maintenance', 'Manual backup of selected files to external storage, basic password advice and equipment inventory. Evaluation is a written checklist and an oral examination.')],
 ['Describe routine setup and maintenance procedures for a small desktop laboratory.', 'Prepare a checklist for common computer support tasks.']),
('Introduction to Artificial Intelligence', [
 ('Historical Overview', 'Origins of artificial intelligence, common definitions and examples from early systems. Teaching uses historical descriptions and textbook case studies.'),
 ('Elementary Search', 'Breadth-first search and depth-first search illustrated with small fixed state trees. Students manually trace a search order.'),
 ('Rule-Based Systems', 'Facts, production rules and simple expert-system diagrams. Discuss a small rule set for a familiar classification problem.'),
 ('Knowledge Representation', 'Introductory semantic networks and simple propositional statements. Assessment uses short answers, definitions and hand-drawn knowledge diagrams.')],
 ['Describe early artificial intelligence approaches and terminology.', 'Trace simple search trees and explain a small production-rule system.']),
('Academic Mini Project and Seminar', [
 ('Topic Selection', 'Choose a familiar classroom problem from a list supplied by the instructor. Prepare a brief objective and a handwritten description of the proposed solution.'),
 ('Local Demonstration', 'Develop a small menu-driven program that reads and writes local text files. Use a fixed sample dataset prepared by the project team.'),
 ('Project Report', 'Prepare screenshots, flowcharts and a description of program functions. Include a summary of the work completed and a short bibliography.'),
 ('Final Presentation', 'Demonstrate the program on one classroom computer and answer oral questions. Marks are based on report submission, presentation and demonstration of the selected examples.')],
 ['Develop a small program for a familiar classroom problem.', 'Present a project report and demonstrate basic program functions.']),
]

NAVY = colors.HexColor('#12263A')
MUTED = colors.HexColor('#536779')
styles = {
    'title': ParagraphStyle('Title', fontName='Helvetica-Bold', fontSize=30, leading=35, textColor=NAVY, spaceAfter=18),
    'subtitle': ParagraphStyle('Subtitle', fontName='Helvetica', fontSize=13, leading=20, textColor=MUTED, spaceAfter=14),
    'course': ParagraphStyle('Course', fontName='Helvetica-Bold', fontSize=17, leading=22, textColor=NAVY, spaceAfter=12),
    'label': ParagraphStyle('Label', fontName='Helvetica-Bold', fontSize=10, leading=15, textColor=MUTED, spaceAfter=10),
    'unit': ParagraphStyle('Unit', fontName='Helvetica-Bold', fontSize=11, leading=15, textColor=NAVY, spaceBefore=15, spaceAfter=5),
    'body': ParagraphStyle('Body', fontName='Helvetica', fontSize=10.5, leading=16, textColor=NAVY, spaceAfter=5),
    'outcome': ParagraphStyle('Outcome', fontName='Helvetica', fontSize=10, leading=15, textColor=NAVY, spaceAfter=7),
}


def paragraph(text, style):
    return Paragraph(escape(text), styles[style])


def build(filename, title, subtitle, courses, practical, accent):
    path = OUTPUT / filename
    document = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=52, rightMargin=52,
                                 topMargin=56, bottomMargin=48, title=title, author='CIS Sample Curriculum')
    story = [Spacer(1, 52), paragraph('CIS / SAMPLE CURRICULUM', 'label'),
             HRFlowable(width='100%', thickness=4, color=accent), Spacer(1, 28),
             paragraph(title, 'title'), paragraph(subtitle, 'subtitle'), Spacer(1, 18),
             paragraph('Bachelor of Technology - Computer Science and Engineering', 'body'),
             paragraph('Selected core-course sequence | Eight semesters | Eight courses | 32 credits', 'body'),
             Spacer(1, 28), paragraph('Document scope', 'unit'),
             paragraph('This fictional syllabus contains a selected core sequence for application testing. It is not a complete degree programme, an accredited curriculum or an institutional policy document.', 'body'),
             paragraph('Each course specifies taught units, learning outcomes and contact hours. L, T and P denote weekly lecture, tutorial and practical hours during the relevant semester.', 'body'),
             Spacer(1, 15), paragraph('Teaching and assessment', 'unit'),
             paragraph('Practical work, reproducible implementations, evaluation and project evidence accompany the taught material.' if practical else 'The course sequence emphasizes introductory lectures, written examinations, textbook examples and a small local project.', 'body')]
    for idx, (name, units, outcomes) in enumerate(courses, 1):
        story += [PageBreak(), paragraph(f'SEMESTER {idx}', 'label'),
                  paragraph(f'Course CS{idx}01: {name}', 'course'),
                  paragraph(f'Credits: 4 | L: {3 if practical else 4}, T: 0, P: {2 if practical else 0}', 'label'),
                  HRFlowable(width='100%', thickness=1.3, color=accent)]
        for unit_idx, (heading, description) in enumerate(units, 1):
            story += [paragraph(f'UNIT {unit_idx}: {heading}', 'unit'), paragraph(description, 'body')]
        story += [Spacer(1, 14), paragraph('Learning outcomes', 'unit')]
        for co_idx, outcome in enumerate(outcomes, 1):
            story.append(paragraph(f'CO{co_idx}: {outcome}', 'outcome'))

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setStrokeColor(colors.HexColor('#D9E2EA'))
        canvas.line(52, 37, A4[0]-52, 37)
        canvas.setFont('Helvetica', 8)
        canvas.setFillColor(MUTED)
        canvas.drawString(52, 24, 'Synthetic syllabus | CIS upload sample')
        canvas.drawRightString(A4[0]-52, 24, f'{doc.page}')
        canvas.restoreState()
    document.build(story, onFirstPage=footer, onLaterPages=footer)
    return path


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    PREVIEW.mkdir(parents=True, exist_ok=True)
    paths = [build('Curriculum_Important_Topics_Covered.pdf', 'Modern Computing Curriculum',
                   'Broad topic coverage with assessed practical work', MODERN, True, colors.HexColor('#007F82')),
             build('Curriculum_Important_Topics_Missing.pdf', 'Foundational Computing Curriculum',
                   'Introductory topic coverage and classroom assessment', FOUNDATIONAL, False, colors.HexColor('#B56B2B'))]
    summaries = []
    for path in paths:
        parsed = CurriculumDocumentExtractor.parse_curriculum_structure(str(path))
        assert parsed['total_courses'] == 8, parsed['total_courses']
        assert parsed['total_credits'] == 32
        assert [c['semester'] for c in parsed['courses']] == list(range(1, 9))
        assert all(len(c['topics']) == 4 and len(c['outcomes']) == 2 for c in parsed['courses'])
        with pymupdf.open(path) as pdf:
            assert len(pdf) == 9, len(pdf)
            # Render every page for visual inspection; no screenshots enter the deliverables.
            for idx, page in enumerate(pdf):
                page.get_pixmap(matrix=pymupdf.Matrix(1, 1)).save(PREVIEW / f'{path.stem}_{idx+1}.png')
            summaries.append({'path': str(path), 'pages': len(pdf), 'courses': parsed['total_courses'],
                              'units': sum(len(c['topics']) for c in parsed['courses']), 'credits': parsed['total_credits']})
    # The weak syllabus omits target topics entirely, rather than listing them as absent.
    weak = CurriculumDocumentExtractor.extract_text(str(paths[1])).lower()
    strong = CurriculumDocumentExtractor.extract_text(str(paths[0])).lower()
    for term in ['docker', 'kubernetes', 'fastapi', 'typescript', 'pgvector', 'langgraph', 'ci/cd', 'rag']:
        assert re.search(r'\b' + re.escape(term) + r'\b', strong), term
        assert not re.search(r'\b' + re.escape(term) + r'\b', weak), term
    print(json.dumps(summaries, indent=2))


if __name__ == '__main__':
    main()
