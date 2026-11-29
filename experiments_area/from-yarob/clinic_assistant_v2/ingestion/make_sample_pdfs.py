"""Write the three sample clinic PDFs (made-up data) into ingestion/pdfs/.

Run once with:  uv run python -m ingestion.make_sample_pdfs
The generated PDFs are committed, so ingestion works without this script.
"""

from pathlib import Path

from fpdf import FPDF

PDF_DIR = Path(__file__).parent / "pdfs"

DOCUMENTS = {
    "doctors.pdf": (
        "Al Noor Clinic - Our Doctors",
        [
            (
                "Dr. Sara Al-Harthy - Dermatology. Treats skin problems such as acne, eczema, "
                "rashes, psoriasis and moles. Works on Sunday and Tuesday, 9:00 to 15:00."
            ),
            (
                "Dr. Omar Al-Balushi - General Practice. First visit for fever, flu, cough, "
                "check-ups and referrals. Works Sunday to Thursday, 8:00 to 16:00."
            ),
            (
                "Dr. Layla Al-Said - Pediatrics. Children from newborn to 14 years, vaccinations "
                "and growth checks. Works on Monday and Wednesday, 9:00 to 14:00."
            ),
            (
                "Dr. Khalid Al-Rawahi - Cardiology. Heart and blood pressure problems, chest "
                "pain follow-ups and ECG. Works on Tuesday and Thursday, 10:00 to 16:00."
            ),
        ],
    ),
    "facilities.pdf": (
        "Al Noor Clinic - Facilities",
        [
            (
                "Departments: General Practice and Pediatrics are on the ground floor. "
                "Dermatology and Cardiology are on the first floor. Radiology and the "
                "laboratory are in the basement."
            ),
            (
                "Parking: free visitor parking for 80 cars in front of the main entrance. "
                "Disabled parking spaces are next to the entrance ramp."
            ),
            (
                "Pharmacy: on the ground floor next to reception. Open Sunday to Thursday "
                "8:00 to 20:00 and Saturday 9:00 to 13:00. Closed on Friday."
            ),
        ],
    ),
    "policies.pdf": (
        "Al Noor Clinic - Booking and Cancellation Policy",
        [
            (
                "Booking: appointments can be booked through the chat assistant, by phone or "
                "at reception. Bookings are made in the doctor's working days only. Please "
                "arrive 10 minutes early and bring your ID card."
            ),
            (
                "Cancellation: cancel at least 24 hours before your appointment. Late "
                "cancellations or missed appointments twice in a row may require booking at "
                "reception for the next visit."
            ),
            (
                "Late arrival: if you are more than 15 minutes late, the appointment may be "
                "moved to the next free slot."
            ),
        ],
    ),
}


def write_pdf(path: Path, title: str, paragraphs: list[str]) -> None:
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 16)
    pdf.multi_cell(0, 10, title)
    pdf.set_font("Helvetica", size=11)
    for paragraph in paragraphs:
        pdf.ln(4)
        pdf.multi_cell(0, 6, paragraph)
    pdf.output(str(path))


def main() -> None:
    PDF_DIR.mkdir(exist_ok=True)
    for file_name, (title, paragraphs) in DOCUMENTS.items():
        write_pdf(PDF_DIR / file_name, title, paragraphs)
        print(f"Wrote {PDF_DIR / file_name}")


if __name__ == "__main__":
    main()
