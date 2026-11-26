import { Link } from 'react-router-dom'

import AuthLayout from '../components/auth/AuthLayout'
import LoginForm from '../components/auth/LoginForm'

export default function Login() {
  return (
    <AuthLayout
      title="Welcome back"
      subtitle="Sign in to ask questions about your financial workbooks"
      footer={
        <>
          New here?{' '}
          <Link to="/signup" className="font-semibold text-violet-700 hover:text-fuchsia-700 hover:underline dark:text-violet-300">
            Create an account
          </Link>
        </>
      }
    >
      <LoginForm />
    </AuthLayout>
  )
}
