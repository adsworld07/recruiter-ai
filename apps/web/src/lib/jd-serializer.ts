export interface JDStructuredData {
  intro?: string;
  companyContext?: string;
  about: string;
  responsibilities: string;
  expectations: string;
  niceToHave: string;
  skills?: string;
}

export function serializeJD(data: JDStructuredData): string {
  const parts: string[] = [];

  if (data.intro && data.intro.trim()) {
    parts.push(data.intro.trim());
  }

  if (data.companyContext && data.companyContext.trim()) {
    parts.push(`About the Company\n\n${data.companyContext.trim()}`);
  }

  if (data.about && data.about.trim()) {
    parts.push(`About the role\n\n${data.about.trim()}`);
  }

  if (data.responsibilities && data.responsibilities.trim()) {
    parts.push(`What you'll do\n\n${data.responsibilities.trim()}`);
  }

  if (data.expectations && data.expectations.trim()) {
    parts.push(`What we're looking for\n\n${data.expectations.trim()}`);
  }

  if (data.niceToHave && data.niceToHave.trim()) {
    parts.push(`Nice-to-have\n\n${data.niceToHave.trim()}`);
  }

  if (data.skills && data.skills.trim()) {
    parts.push(`Skills\n\n${data.skills.trim()}`);
  }

  return parts.join('\n\n');
}

export function deserializeJD(markdown: string | null | undefined): JDStructuredData {
  const result: JDStructuredData = {
    about: "",
    responsibilities: "",
    expectations: "",
    niceToHave: "",
    skills: "",
  };

  if (!markdown || !markdown.trim()) {
    return result;
  }

  const lines = markdown.split('\n');
  
  type SectionType = 'intro' | 'companyContext' | 'about' | 'responsibilities' | 'expectations' | 'niceToHave' | 'skills';
  let currentSection: SectionType = 'intro';
  let currentContent: string[] = [];
  let foundAnyHeader = false;
  
  const saveSection = () => {
    const text = currentContent.join('\n').trim();
    if (text) {
      if (currentSection === 'intro') {
        result.intro = text;
      } else if (currentSection === 'companyContext') {
        result.companyContext = text;
      } else {
        result[currentSection] = text;
      }
    }
  };

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const trimmed = line.trim();

    if (trimmed === 'About the Company') {
      saveSection();
      foundAnyHeader = true;
      currentSection = 'companyContext';
      currentContent = [];
    } else if (trimmed === 'About the role') {
      saveSection();
      foundAnyHeader = true;
      currentSection = 'about';
      currentContent = [];
    } else if (trimmed === "What you'll do") {
      saveSection();
      foundAnyHeader = true;
      currentSection = 'responsibilities';
      currentContent = [];
    } else if (trimmed === "What we're looking for") {
      saveSection();
      foundAnyHeader = true;
      currentSection = 'expectations';
      currentContent = [];
    } else if (/^Nice[- ]to[- ]have$/.test(trimmed)) { // descriptions saved before the hyphen still read back
      saveSection();
      foundAnyHeader = true;
      currentSection = 'niceToHave';
      currentContent = [];
    } else if (trimmed === 'Skills') {
      saveSection();
      foundAnyHeader = true;
      currentSection = 'skills';
      currentContent = [];
    } else {
      currentContent.push(line);
    }
  }
  
  saveSection();

  // If no standard headers were found at all, treat the entire string as legacy unstructured 'about'
  if (!foundAnyHeader) {
    result.intro = "";
    result.about = markdown.trim();
  }

  return result;
}
