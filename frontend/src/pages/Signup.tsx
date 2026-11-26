import { Link } from 'react-router-dom'

import AuthLayout from '../components/auth/AuthLayout'
import SignupForm from '../components/auth/SignupForm'

export default function Signup() {
  return (
    <AuthLayout
      title="Create your account"
      subtitle="Upload Excel workbooks and chat with your data"
      footer={
        <>
          Already have an account?{' '}
          <Link to="/login" className="font-semibold text-violet-700 hover:text-fuchsia-700 hover:underline dark:text-violet-300">
            Sign in
          </Link>
        </>
      }
    >
      <SignupForm />
    </AuthLayout>
  )
}
