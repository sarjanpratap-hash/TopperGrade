import {
  Brain, Wand2, Library, BarChart3, ScanText, LayoutDashboard,
  Upload, FileText, Users, Clock, Zap, Shield, Sparkles,
} from "lucide-react";

export const HERO_HEADLINES = [
  "Grade Smarter. Create Better Exams. Teach with AI.",
  "AI That Grades Like an Expert Teacher",
  "Save Hours on Grading Every Week",
  "The Complete AI Platform for Modern Educators",
  "Build Exams. Grade Faster. Improve Learning.",
  "Your Intelligent Teaching Assistant",
];

export const TRUSTED_BY = [
  "Schools",
  "Colleges",
  "Coaching Institutes",
  "Universities",
  "Educational Organizations",
];

export const FEATURES = [
  {
    icon: Brain,
    title: "AI Grading",
    desc: "Upload scanned answer sheets, apply rubric-based grading, and deliver instant feedback with semantic understanding.",
    color: "from-violet-500 to-purple-600",
    points: ["Automatic evaluation", "Rubric-based grading", "Instant feedback"],
  },
  {
    icon: Wand2,
    title: "AI Exam Paper Generator",
    desc: "Generate professional papers from the latest syllabus. Previous papers inform pattern only — never copied.",
    color: "from-indigo-500 to-blue-600",
    points: ["Syllabus-driven", "Pattern analysis", "All exam types"],
  },
  {
    icon: Library,
    title: "AI Question Bank",
    desc: "Store, search, and reuse questions. Generate smart variations for every assessment.",
    color: "from-emerald-500 to-teal-600",
    points: ["Instant search", "Reuse & remix", "AI variations"],
  },
  {
    icon: BarChart3,
    title: "Analytics",
    desc: "Student insights, class performance, weak topic detection, and progress tracking in one view.",
    color: "from-orange-500 to-amber-600",
    points: ["Weak topic detection", "Class performance", "Progress tracking"],
  },
  {
    icon: ScanText,
    title: "OCR Engine",
    desc: "Extract handwritten and printed text from PDFs and images with production-grade accuracy.",
    color: "from-cyan-500 to-sky-600",
    points: ["PDF & images", "Handwriting support", "High accuracy"],
  },
  {
    icon: LayoutDashboard,
    title: "Teacher Dashboard",
    desc: "Manage classes, students, exams, results, and question banks from a unified command center.",
    color: "from-pink-500 to-rose-600",
    points: ["Classes & students", "Exams & results", "Question banks"],
  },
];

export const HOW_IT_WORKS = [
  { step: "01", title: "Upload Syllabus", desc: "Upload or paste your latest syllabus — the foundation for every AI-generated paper.", icon: Upload },
  { step: "02", title: "Generate Question Paper", desc: "Choose exam type, difficulty, and blueprint. AI creates an original paper in minutes.", icon: Wand2 },
  { step: "03", title: "Students Take Exam", desc: "Distribute digitally or print. Collect answer sheets as PDFs or scanned images.", icon: FileText },
  { step: "04", title: "AI Grades Automatically", desc: "OCR extracts answers, AI scores against your rubric, and teachers review with confidence.", icon: Sparkles },
];

export const COMPARISON = {
  traditional: [
    "Manual grading for hours",
    "Handwritten paper creation",
    "Days of repetitive work",
    "No performance analytics",
    "Zero workflow automation",
  ],
  toppergrade: [
    "AI grading in minutes",
    "AI paper generation from syllabus",
    "Complete assessments in one session",
    "Advanced insights & weak topics",
    "End-to-end automation",
  ],
};

export const EXAM_WORKFLOW = [
  "Upload syllabus",
  "Upload previous papers (optional)",
  "Choose exam type",
  "Choose difficulty",
  "Generate paper",
  "Preview & edit",
  "Export PDF",
];

export const TESTIMONIALS = [
  {
    name: "Priya Sharma",
    role: "Mathematics Teacher",
    org: "Delhi Public School",
    quote: "TopperGrade transformed our assessment workflow. I generate unit tests in minutes and grade 200 sheets before lunch.",
    rating: 5,
    avatar: "PS",
  },
  {
    name: "Dr. Rajesh Kumar",
    role: "Principal",
    org: "Mumbai International College",
    quote: "The analytics alone justified the investment. We finally see which topics need intervention across every class.",
    rating: 5,
    avatar: "RK",
  },
  {
    name: "Ananya Singh",
    role: "Chemistry Faculty",
    org: "Pune Coaching Academy",
    quote: "OCR handles mixed handwriting better than anything we've tried. Teachers trust the AI scores and adjust quickly.",
    rating: 5,
    avatar: "AS",
  },
  {
    name: "Vikram Mehta",
    role: "HOD, Computer Science",
    org: "State University",
    quote: "From syllabus upload to exported question papers — the entire pipeline feels enterprise-grade and remarkably fast.",
    rating: 5,
    avatar: "VM",
  },
];

export const PRICING = [
  {
    name: "Free",
    price: "₹0",
    period: "forever",
    desc: "Perfect for individual teachers exploring AI grading.",
    features: ["10 sheets/month", "Basic OCR", "Email support", "1 exam template"],
    cta: "Start Free",
    highlighted: false,
  },
  {
    name: "Pro",
    price: "₹999",
    period: "/month",
    desc: "For active teachers and departments scaling assessments.",
    features: [
      "Unlimited grading",
      "AI Paper Generator",
      "Advanced analytics",
      "Question bank",
      "Priority support",
    ],
    cta: "Start Pro Trial",
    highlighted: true,
  },
  {
    name: "Enterprise",
    price: "Custom",
    period: "",
    desc: "For schools, universities, and large coaching networks.",
    features: [
      "Unlimited users",
      "SSO & admin controls",
      "Dedicated onboarding",
      "Custom integrations",
      "SLA & phone support",
    ],
    cta: "Book a Demo",
    highlighted: false,
  },
];

export const FAQS = [
  {
    id: "faq-1",
    q: "How accurate is AI grading compared to manual marking?",
    a: "TopperGrade combines OCR extraction with semantic AI scoring and rubric alignment. Teachers review every result and can override marks — most schools report 90%+ agreement with expert human grading after calibration.",
  },
  {
    id: "faq-2",
    q: "Can I generate exams from my own syllabus?",
    a: "Yes. Upload a syllabus file or paste text manually. The AI Paper Generator creates original questions aligned to your units and chapters. Previous year papers are used only for pattern analysis, never copied.",
  },
  {
    id: "faq-3",
    q: "What file formats are supported for answer sheets?",
    a: "We support PDF, PNG, JPG, and JPEG for answer sheets and syllabus uploads. DOCX and TXT are supported for syllabus and question content.",
  },
  {
    id: "faq-4",
    q: "Is student data secure?",
    a: "Yes. TopperGrade uses JWT authentication, encrypted storage, role-based access, and secure API communication. Enterprise plans include additional admin controls and compliance options.",
  },
  {
    id: "faq-5",
    q: "Do I need technical skills to get started?",
    a: "No. The platform is designed for teachers. Upload files, follow the guided wizard, and review AI-generated results in a clean dashboard — no coding required.",
  },
  {
    id: "faq-6",
    q: "Can multiple teachers use one school account?",
    a: "Pro supports individual teachers. Enterprise includes multi-user administration, shared analytics, and centralized billing for institutions.",
  },
];

export const STATS = [
  { value: "98.5%", label: "OCR Accuracy", icon: ScanText },
  { value: "< 30s", label: "Per Sheet", icon: Clock },
  { value: "10K+", label: "Sheets Graded", icon: FileText },
  { value: "4.9★", label: "Teacher Rating", icon: Users },
];

export const HERO_FEATURES = [
  { icon: Zap, text: "Grade 200 sheets in minutes" },
  { icon: Shield, text: "Enterprise-grade security" },
  { icon: Sparkles, text: "AI papers from syllabus" },
];
