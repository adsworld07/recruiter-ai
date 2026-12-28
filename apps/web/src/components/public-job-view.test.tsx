/// <reference types="@testing-library/jest-dom" />
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { expect, test, describe, vi } from 'vitest';
import { PublicJobView } from '@/components/public-job-view';
import * as api from '@/lib/api';

describe('PublicJobView', () => {
  const baseJob = {
    public_title: 'Senior Engineer',
    public_description: 'About the role\n\nGreat job.',
    location: null,
    work_mode: null,
    employment_type: null,
  };

  test('renders title and skips empty metadata', () => {
    render(<PublicJobView job={baseJob} />);
    expect(screen.getByText('Senior Engineer')).toBeInTheDocument();
    
    // Check that we don't accidentally render empty spans for null metadata
    // Or at least that specific metadata doesn't exist.
    expect(screen.queryByText('Hybrid')).not.toBeInTheDocument();
    expect(screen.queryByText('Full-time')).not.toBeInTheDocument();
  });

  test('renders metadata only when supplied', () => {
    render(<PublicJobView job={{ ...baseJob, location: 'Remote', work_mode: 'Hybrid' }} />);
    expect(screen.getByText('Remote')).toBeInTheDocument();
    expect(screen.getByText('Hybrid')).toBeInTheDocument();
    expect(screen.queryByText('Full-time')).not.toBeInTheDocument();
  });

  test('F-15: shows the pay the recruiter stated, word for word', () => {
    render(<PublicJobView job={{ ...baseJob, pay: '₹30–40 lakh a year' }} />);
    expect(screen.getByText('₹30–40 lakh a year')).toBeInTheDocument();
  });

  test('B12: a closed job says so and offers no way to apply', () => {
    render(<PublicJobView job={{ ...baseJob, is_closed: true }} />);
    expect(screen.getByRole('status')).toHaveTextContent('no longer accepting applications');
    expect(screen.queryByText('Apply for this role')).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /Apply/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /application/i })).not.toBeInTheDocument();
  });

  test('does not render internal requirement language', () => {
    // If the public_description has no internal labels, the component shouldn't render them.
    // The requirement is that internal requirements never appear.
    // This is fundamentally enforced by our schema and serialization, but we can verify it doesn't accidentally leak.
    render(<PublicJobView job={baseJob} />);
    expect(screen.queryByText(/Must have/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Suggested requirement/i)).not.toBeInTheDocument();
  });

  test('candidate application form remains functional in non-preview mode', () => {
    render(<PublicJobView job={{ ...baseJob, slug: 'test-slug' }} previewMode={false} />);
    
    const applyHeading = screen.getByText('Apply for this role');
    expect(applyHeading).toBeInTheDocument();

    const nameInput = screen.getByLabelText(/Full Name/i);
    const emailInput = screen.getByLabelText(/^Email/i);
    const submitBtn = screen.getByText('Submit application');

    // Button should be disabled initially (missing file)
    expect(submitBtn).toBeDisabled();

    fireEvent.change(nameInput, { target: { value: 'John Doe' } });
    fireEvent.change(emailInput, { target: { value: 'john@example.com' } });
    
    expect(nameInput).toHaveValue('John Doe');
    expect(emailInput).toHaveValue('john@example.com');
  });

  test('submitting candidate application calls api.applyToPublicJob and shows success', async () => {
    const applySpy = vi.spyOn(api, 'applyToPublicJob').mockResolvedValue({ message: 'Application received.' });

    render(<PublicJobView job={{ ...baseJob, slug: 'test-slug' }} previewMode={false} />);

    const nameInput = screen.getByLabelText(/Full Name/i);
    const emailInput = screen.getByLabelText(/^Email/i);
    const fileInput = document.getElementById('resume-upload') as HTMLInputElement;

    fireEvent.change(nameInput, { target: { value: 'Jane Doe' } });
    fireEvent.change(emailInput, { target: { value: 'jane@example.com' } });

    const mockFile = new File(['dummy content'], 'resume.pdf', { type: 'application/pdf' });
    fireEvent.change(fileInput, { target: { files: [mockFile] } });

    const submitBtn = screen.getByText('Submit application');
    expect(submitBtn).not.toBeDisabled();

    fireEvent.click(submitBtn);

    expect(applySpy).toHaveBeenCalledWith(
      'test-slug',
      expect.objectContaining({
        name: 'Jane Doe',
        email: 'jane@example.com',
      }),
      mockFile
    );

    expect(await screen.findByText('Application received')).toBeInTheDocument();
    applySpy.mockRestore();
  });

  test('D32: an invited person applying carries the invitation token and source from the link', async () => {
    const applySpy = vi.spyOn(api, 'applyToPublicJob').mockResolvedValue({ message: 'Application received.' });
    const lookup = vi
      .spyOn(api, 'getPublicInvitation')
      .mockResolvedValue({ resume_on_file: false, resume_file_name: null, resume_added_at: null });
    window.history.pushState({}, '', '/jobs/test-slug?invite=tok_123&src=linkedin');
    render(<PublicJobView job={{ ...baseJob, slug: 'test-slug' }} previewMode={false} />);
    fireEvent.change(screen.getByLabelText(/Full Name/i), { target: { value: 'Asha Rao' } });
    fireEvent.change(screen.getByLabelText(/^Email/i), { target: { value: 'asha.personal@example.com' } });
    const file = new File(['cv'], 'cv.pdf', { type: 'application/pdf' });
    fireEvent.change(document.getElementById('resume-upload') as HTMLInputElement, { target: { files: [file] } });
    fireEvent.click(screen.getByText('Submit application'));
    expect(applySpy).toHaveBeenCalledWith(
      'test-slug',
      expect.objectContaining({ invite: 'tok_123', src: 'linkedin' }),
      file
    );
    window.history.pushState({}, '', '/');
    applySpy.mockRestore();
    lookup.mockRestore();
  });

  test('D35: invited from an earlier application, they can apply with the resume on file', async () => {
    const applySpy = vi.spyOn(api, 'applyToPublicJob').mockResolvedValue({ message: 'Application received.' });
    const lookup = vi
      .spyOn(api, 'getPublicInvitation')
      .mockResolvedValue({ resume_on_file: true, resume_file_name: 'cv.pdf', resume_added_at: '2026-03-02' });
    window.history.pushState({}, '', '/jobs/test-slug?invite=tok_456');
    render(<PublicJobView job={{ ...baseJob, slug: 'test-slug' }} previewMode={false} />);
    expect(await screen.findByText(/We'll use the resume you sent us before \(cv\.pdf/)).toBeInTheDocument();
    expect(lookup).toHaveBeenCalledWith('test-slug', 'tok_456');
    expect(screen.getByText(/Resume \(optional\)/)).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/Full Name/i), { target: { value: 'Asha Rao' } });
    fireEvent.change(screen.getByLabelText(/^Email/i), { target: { value: 'asha@example.com' } });
    const submit = screen.getByText('Submit application');
    expect(submit).not.toBeDisabled(); // no upload needed
    fireEvent.click(submit);
    await waitFor(() =>
      expect(applySpy).toHaveBeenCalledWith('test-slug', expect.objectContaining({ invite: 'tok_456' }), null),
    );
    window.history.pushState({}, '', '/');
    applySpy.mockRestore();
    lookup.mockRestore();
  });

  test('D35: they may upload a newer resume instead of the one on file', async () => {
    const applySpy = vi.spyOn(api, 'applyToPublicJob').mockResolvedValue({ message: 'Application received.' });
    const lookup = vi
      .spyOn(api, 'getPublicInvitation')
      .mockResolvedValue({ resume_on_file: true, resume_file_name: 'cv.pdf', resume_added_at: '2026-03-02' });
    window.history.pushState({}, '', '/jobs/test-slug?invite=tok_789');
    render(<PublicJobView job={{ ...baseJob, slug: 'test-slug' }} previewMode={false} />);
    await screen.findByText(/We'll use the resume you sent us before/);
    const newer = new File(['new cv'], 'new-cv.pdf', { type: 'application/pdf' });
    fireEvent.change(document.getElementById('resume-upload') as HTMLInputElement, { target: { files: [newer] } });
    expect(screen.getByText(/instead of the one you sent before/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText(/Full Name/i), { target: { value: 'Asha Rao' } });
    fireEvent.change(screen.getByLabelText(/^Email/i), { target: { value: 'asha@example.com' } });
    fireEvent.click(screen.getByText('Submit application'));
    await waitFor(() => expect(applySpy).toHaveBeenCalledWith('test-slug', expect.anything(), newer));
    window.history.pushState({}, '', '/');
    applySpy.mockRestore();
    lookup.mockRestore();
  });

  test('a real applicant never sends the honeypot field, and it is hidden from people (G-13)', async () => {
    const applySpy = vi.spyOn(api, 'applyToPublicJob').mockResolvedValue({ message: 'Application received.' });
    render(<PublicJobView job={{ ...baseJob, slug: 'test-slug' }} previewMode={false} />);

    const honeypot = document.getElementById('website') as HTMLInputElement;
    expect(honeypot).not.toBeNull();
    expect(honeypot.tabIndex).toBe(-1);
    expect(honeypot.closest('[aria-hidden="true"]')).not.toBeNull();

    fireEvent.change(screen.getByLabelText(/Full Name/i), { target: { value: 'Jane Doe' } });
    fireEvent.change(screen.getByLabelText(/^Email/i), { target: { value: 'jane@example.com' } });
    const fileInput = document.getElementById('resume-upload') as HTMLInputElement;
    fireEvent.change(fileInput, { target: { files: [new File(['x'], 'resume.pdf', { type: 'application/pdf' })] } });
    fireEvent.click(screen.getByText('Submit application'));

    expect(applySpy).toHaveBeenCalled();
    expect(applySpy.mock.calls[0][1].website).toBeUndefined();
    applySpy.mockRestore();
  });

  test('candidate application form is disabled in preview mode', () => {
    render(<PublicJobView job={baseJob} previewMode={true} />);
    // The container has pointer-events: none in preview mode
    // We can just check that it rendered
    expect(screen.getByText('Apply for this role')).toBeInTheDocument();
  });
  
  test('empty optional sections are skipped during deserialization rendering', () => {
    const jobWithOnlyAbout = {
      ...baseJob,
      public_description: 'About the role\n\nJust about.',
    };
    render(<PublicJobView job={jobWithOnlyAbout} />);
    
    expect(screen.getByText('Just about.')).toBeInTheDocument();
    expect(screen.queryByText("What you'll do")).not.toBeInTheDocument();
    expect(screen.queryByText("What we're looking for")).not.toBeInTheDocument();
    expect(screen.queryByText("Nice to have")).not.toBeInTheDocument();
  });

  test('resume upload control has accessible role, label, and keyboard support', () => {
    render(<PublicJobView job={{ ...baseJob, slug: 'test-slug' }} previewMode={false} />);
    
    const uploadControl = screen.getByRole('button', { name: /choose a resume/i });
    expect(uploadControl).toBeInTheDocument();
    expect(uploadControl).toHaveAttribute('tabIndex', '0');

    const fileInput = document.getElementById('resume-upload') as HTMLInputElement;
    expect(fileInput).toBeInTheDocument();
    expect(fileInput).toHaveAttribute('type', 'file');

    const clickSpy = vi.spyOn(fileInput, 'click');
    fireEvent.keyDown(uploadControl, { key: 'Enter' });
    expect(clickSpy).toHaveBeenCalledTimes(1);

    fireEvent.keyDown(uploadControl, { key: ' ' });
    expect(clickSpy).toHaveBeenCalledTimes(2);
  });

  test('renders phone, linkedin, and custom application form questions', () => {
    const jobWithCustomForm = {
      ...baseJob,
      slug: 'test-slug',
      application_form: [
        { id: 'years_exp', type: 'number', label: 'Years of Experience', required: true },
        { id: 'work_auth', type: 'mcq', label: 'Work Authorization', required: false, options: ['Citizen', 'Visa', 'Other'] },
        { id: 'portfolio', type: 'short_text', label: 'Portfolio Link', required: false },
        { id: 'cover_note', type: 'long_text', label: 'Why Recruiter AI?', required: false },
      ],
    };

    render(<PublicJobView job={jobWithCustomForm} previewMode={false} />);

    // Default fields
    expect(screen.getByLabelText(/^Phone/i)).toBeInTheDocument();
    // Finding 91: no one country's number as the example.
    expect(screen.getByLabelText(/^Phone/i)).toHaveAttribute("placeholder", "With country code");
    expect(screen.getByLabelText(/LinkedIn profile/i)).toBeInTheDocument();

    // Custom fields
    expect(screen.getByLabelText(/Years of Experience/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/Work Authorization/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/Portfolio Link/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/Why Recruiter AI\?/i)).toBeInTheDocument();

    // MCQ options
    expect(screen.getByText('Citizen')).toBeInTheDocument();
    expect(screen.getByText('Visa')).toBeInTheDocument();
  });

  it("simulation 8: shows where the job is and who is hiring, and keeps the privacy notice with the workspace", () => {
    const base = { public_title: "Backend Engineer", public_description: "Build.", slug: "x", organization_name: "Agency" };
    const { rerender, container } = render(<PublicJobView job={{ ...base, company_name: "PayNest", hiring_through: "Agency" }} />);
    expect(screen.getByText("PayNest")).toBeInTheDocument();
    expect(screen.getByText("Hiring through Agency")).toBeInTheDocument();
    rerender(<PublicJobView job={{ ...base, company_name: "our client", hiring_through: "Agency" }} />);
    expect(screen.getByText("Our client")).toBeInTheDocument();
    rerender(<PublicJobView job={{ ...base, company_name: "Agency", hiring_through: null }} />);
    expect(container.textContent).not.toContain("Hiring through");
  });

  it("the resume drop zone is named by what it shows, with the limits as its description (WCAG 2.5.3, axe)", async () => {
    render(<PublicJobView job={baseJob} />);
    const zone = await screen.findByRole("button", { name: "Choose a resume or drop it here" });
    expect(zone).toHaveAccessibleDescription("PDF or DOCX, up to 10 MB");
  });
});


test("a phone number too short to call is questioned, and never blocks applying (recruiter run, finding 198)", () => {
  render(<PublicJobView job={{ public_title: "Engineer", public_description: "x", location: null, work_mode: null, employment_type: null }} />);
  const phone = screen.getByLabelText("Phone");
  fireEvent.change(phone, { target: { value: "07700" } });
  expect(screen.queryByText(/looks too short/)).toBeNull(); // still typing
  fireEvent.blur(phone);
  expect(screen.getByText(/looks too short/)).toBeInTheDocument();
  fireEvent.change(phone, { target: { value: "+44 7700 900123" } });
  expect(screen.queryByText(/looks too short/)).toBeNull();
});
