import { initializeApp } from 'https://www.gstatic.com/firebasejs/13.4.0/firebase-app.js';
import { getAuth, setPersistence, inMemoryPersistence, GoogleAuthProvider, signInWithPopup,
    signInWithEmailAndPassword, createUserWithEmailAndPassword, sendEmailVerification,
    sendPasswordResetEmail, signOut } from 'https://www.gstatic.com/firebasejs/13.4.0/firebase-auth.js';

export async function setupFirebase({onSession}) {
    const form=document.getElementById('firebaseLoginForm');
    const message=document.getElementById('firebaseMessage');
    const email=document.getElementById('firebaseEmail');
    const password=document.getElementById('firebasePassword');
    const buttons=[...form.querySelectorAll('button')];
    const busy=(value)=>buttons.forEach(b=>b.disabled=value);
    busy(true);
    try {
        const config=await fetch('/api/firebase-config',{cache:'no-store'});
        if (!config.ok) throw new Error('Configuration unavailable');
        const auth=getAuth(initializeApp(await config.json()));
        await setPersistence(auth,inMemoryPersistence);
        const readable=(e)=>{
            const messages={'auth/invalid-credential':'Incorrect email or password.','auth/email-already-in-use':'Account exists. Sign in or reset your password.',
                'auth/weak-password':'Choose a stronger password.','auth/too-many-requests':'Too many requests. Try again later.',
                'auth/popup-closed-by-user':'Sign-in window was closed.','auth/unauthorized-domain':'This website is not authorized in Firebase.',
                'auth/account-exists-with-different-credential':'Sign in using your original method.'};
            return messages[e.code] || (e.code ? 'Authentication failed. Please retry.' : e.message || 'Sign-in failed.');
        };
        const run=async(fn)=>{
            busy(true); message.textContent='';
            try { await fn(); }
            catch(e){ message.textContent=readable(e); }
            finally { password.value=''; try { await signOut(auth); } catch {} busy(false); }
        };
        const exchange=async(user)=>{
            if(!user.emailVerified){ message.textContent='Verify your email first. Use Resend verification email if needed.'; return; }
            const id_token=await user.getIdToken(true);
            const res=await fetch('/api/firebase-login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id_token})});
            const data=await res.json();
            if(!res.ok)throw new Error(data.error || 'Could not create session');
            await onSession(data);
        };
        form.addEventListener('submit',e=>{e.preventDefault();run(async()=>exchange((await signInWithEmailAndPassword(auth,email.value.trim(),password.value)).user));});
        document.getElementById('firebaseGoogle').addEventListener('click',()=>run(async()=>exchange((await signInWithPopup(auth,new GoogleAuthProvider())).user)));
        document.getElementById('firebaseRegister').addEventListener('click',()=>{
            if(!form.reportValidity())return;
            run(async()=>{const credential=await createUserWithEmailAndPassword(auth,email.value.trim(),password.value);
                await sendEmailVerification(credential.user); message.textContent='Verification email sent. Open its link, then return and sign in.';});
        });
        document.getElementById('firebaseResend').addEventListener('click',()=>{
            if(!form.reportValidity())return;
            run(async()=>{const credential=await signInWithEmailAndPassword(auth,email.value.trim(),password.value);
                if(credential.user.emailVerified){message.textContent='Email already verified. Sign in again.';return;}
                await sendEmailVerification(credential.user);message.textContent='Verification email sent. Check your inbox.';});
        });
        document.getElementById('firebaseReset').addEventListener('click',()=>{
            if(!email.reportValidity())return;
            run(async()=>{await sendPasswordResetEmail(auth,email.value.trim());message.textContent='If an account exists, check your email for reset instructions.';});
        });
    } finally { busy(false); }
}
