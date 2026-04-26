import json
from pathlib import Path
from typing import Optional

import typer
from dotenv import load_dotenv
from rich.console import Console
from rich.table import Table

load_dotenv()

app = typer.Typer(
    name="jobbot",
    help="AI-powered job search automation — Phase 1 CLI",
    add_completion=False,
)
console = Console()


def _ensure_db() -> None:
    from backend.db import init_db
    init_db()


def _default_user_id(db) -> int:
    from backend.models.user import User
    user = db.query(User).first()
    if not user:
        user = User(email="local@jobbot.dev", name="Local User")
        db.add(user)
        db.flush()
    return user.id


@app.command()
def search(
    resume: str = typer.Option(..., "--resume", "-r", help="Path to resume PDF or DOCX"),
    query: str = typer.Option(..., "--query", "-q", help='Job search keywords, e.g. "software engineer"'),
    location: str = typer.Option("Remote", "--location", "-l", help="Job location"),
    limit: int = typer.Option(50, "--limit", help="Max jobs to scrape per source"),
    threshold: int = typer.Option(80, "--threshold", "-t", help="Minimum match score (0-100)"),
    sources: Optional[str] = typer.Option(
        None, "--sources", help="Comma-separated sources: linkedin,indeed"
    ),
) -> None:
    """Parse your resume, scrape jobs, and display top matches."""
    from backend.core.matcher import filter_jobs
    from backend.core.parser import parse_resume
    from backend.core.scraper import scrape_jobs
    from backend.db import get_db
    from backend.models.job import Job
    from backend.models.resume import Resume

    _ensure_db()

    resume_path = Path(resume)
    if not resume_path.exists():
        console.print(f"[red]Error:[/red] Resume file not found: {resume}")
        raise typer.Exit(1)

    with console.status("[cyan]Parsing resume...[/cyan]"):
        profile = parse_resume(str(resume_path))

    console.print(
        f"[green]Parsed:[/green] {profile.get('name', 'Unknown')} — "
        f"{profile.get('total_years_experience', '?')} yrs experience — "
        f"{len(profile.get('skills', []))} skills detected"
    )

    source_list = [s.strip() for s in sources.split(",")] if sources else None

    with console.status(f"[cyan]Scraping jobs for '{query}' in {location}...[/cyan]"):
        raw_jobs = scrape_jobs(query, location=location, limit=limit, sources=source_list)

    console.print(f"[green]Scraped:[/green] {len(raw_jobs)} unique jobs")

    with console.status(f"[cyan]Scoring jobs (threshold ≥{threshold})...[/cyan]"):
        with get_db() as db:
            user_id = _default_user_id(db)

            resume_record = Resume(
                user_id=user_id,
                file_path=str(resume_path.resolve()),
                profile_json=json.dumps(profile),
            )
            db.add(resume_record)
            db.flush()

            matched = filter_jobs(profile, raw_jobs, db, threshold=threshold)

            for job_data in raw_jobs:
                existing = db.query(Job).filter_by(external_id=job_data["external_id"]).first()
                if not existing:
                    db.add(Job(**{k: v for k, v in job_data.items() if k != "score_result"}))

    if not matched:
        console.print(
            f"[yellow]No jobs scored ≥{threshold}. Try a lower --threshold or broader --query.[/yellow]"
        )
        raise typer.Exit(0)

    table = Table(title=f"Top Matches (score ≥{threshold})", show_lines=True)
    table.add_column("#", style="dim", width=4)
    table.add_column("Score", style="cyan", width=7)
    table.add_column("Title", style="bold white")
    table.add_column("Company", style="green")
    table.add_column("Location", style="yellow")
    table.add_column("Reason", style="dim")

    for i, job in enumerate(matched[:20], 1):
        sr = job["score_result"]
        table.add_row(
            str(i),
            str(sr["score"]),
            job["title"],
            job["company"],
            job.get("location", ""),
            sr.get("match_reason", ""),
        )

    console.print(table)
    console.print(
        f"\n[dim]Run [bold]jobbot apply --resume {resume} --job-id <ID>[/bold] "
        "to tailor + generate PDF for a specific job.[/dim]"
    )


@app.command()
def apply(
    resume: str = typer.Option(..., "--resume", "-r", help="Path to resume PDF or DOCX"),
    job_id: int = typer.Option(..., "--job-id", "-j", help="Job ID from the database"),
) -> None:
    """Tailor your resume for a specific job and generate a PDF."""
    from backend.core.parser import parse_resume
    from backend.core.tailor import tailor_resume
    from backend.db import get_db
    from backend.models.application import Application
    from backend.models.job import Job
    from backend.models.resume import Resume

    _ensure_db()

    resume_path = Path(resume)
    if not resume_path.exists():
        console.print(f"[red]Error:[/red] Resume file not found: {resume}")
        raise typer.Exit(1)

    with get_db() as db:
        job = db.get(Job, job_id)
        if not job:
            console.print(f"[red]Error:[/red] Job ID {job_id} not found. Run [bold]jobbot search[/bold] first.")
            raise typer.Exit(1)

        console.print(f"[cyan]Applying to:[/cyan] {job.title} at {job.company}")

        with console.status("[cyan]Parsing resume...[/cyan]"):
            profile = parse_resume(str(resume_path))

        job_dict = {
            "title": job.title,
            "company": job.company,
            "location": job.location,
            "description": job.description,
            "url": job.url,
        }

        with console.status("[cyan]Tailoring resume and generating cover letter...[/cyan]"):
            pdf_path, cover_letter = tailor_resume(profile, job_dict)

        user_id = _default_user_id(db)

        resume_record = Resume(
            user_id=user_id,
            file_path=str(resume_path.resolve()),
            profile_json=json.dumps(profile),
        )
        db.add(resume_record)
        db.flush()

        application = Application(
            user_id=user_id,
            job_id=job_id,
            resume_id=resume_record.id,
            status="applied",
        )
        db.add(application)

    console.print(f"\n[green]Resume PDF:[/green] {pdf_path}")
    console.print(f"[green]Cover letter:[/green] {pdf_path.replace('resume_', 'cover_letter_').replace('.pdf', '.txt')}")
    console.print("\n[bold cyan]Cover Letter Preview:[/bold cyan]")
    console.print(cover_letter[:500] + ("..." if len(cover_letter) > 500 else ""))


@app.command()
def status() -> None:
    """Show all applications and their current statuses."""
    from backend.db import get_db
    from backend.models.application import Application
    from backend.models.job import Job

    _ensure_db()

    with get_db() as db:
        applications = (
            db.query(Application, Job)
            .join(Job, Application.job_id == Job.id)
            .order_by(Application.applied_at.desc())
            .all()
        )

    if not applications:
        console.print("[yellow]No applications yet. Run [bold]jobbot apply[/bold] to get started.[/yellow]")
        return

    STATUS_COLORS = {
        "applied": "cyan",
        "viewed": "yellow",
        "interview": "green",
        "rejected": "red",
        "ghosted": "dim",
    }

    table = Table(title="Application History", show_lines=True)
    table.add_column("ID", style="dim", width=5)
    table.add_column("Date", style="dim", width=12)
    table.add_column("Company", style="bold white")
    table.add_column("Role", style="white")
    table.add_column("Location", style="yellow")
    table.add_column("Status")

    for app_row, job in applications:
        color = STATUS_COLORS.get(app_row.status, "white")
        table.add_row(
            str(app_row.id),
            app_row.applied_at.strftime("%Y-%m-%d"),
            job.company,
            job.title,
            job.location or "",
            f"[{color}]{app_row.status.upper()}[/{color}]",
        )

    console.print(table)
    console.print(f"\n[dim]Total applications: {len(applications)}[/dim]")


if __name__ == "__main__":
    app()
