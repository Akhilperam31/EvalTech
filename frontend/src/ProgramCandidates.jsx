import SubmissionManagement from "./SubmissionManagement";

export default function ProgramCandidates({ programId, sectionId = "", submissionMode = false, submissionCheck = null }) {
  return <SubmissionManagement programId={programId} sectionId={sectionId} submissionMode={submissionMode} submissionCheck={submissionCheck} />;
}
