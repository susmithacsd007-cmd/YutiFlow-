export interface Coordinator {
  name: string;
  group: string;
  role?: "coordinator" | "viewer";
}

export interface Credentials {
  email: string;
  password: string;
}

export interface AuthClient {
  restore(): Promise<Coordinator | null>;
  signIn(credentials: Credentials): Promise<Coordinator>;
  signOut(): Promise<void>;
}

