using System;
using System.Collections.Generic;
using System.Threading;

namespace AgentBridge
{
    /// <summary>Runs work on Unity's main thread (the only safe place to touch the world) and waits for it.</summary>
    internal static class MainThread
    {
        private const int Queued = 0, Running = 1, Cancelled = 2;

        private class Job
        {
            public Func<object> Work;
            public object Result;
            public Exception Error;
            public int State = Queued;
            public readonly ManualResetEventSlim Done = new ManualResetEventSlim(false);
        }

        private static readonly Queue<Job> queue = new Queue<Job>();

        public static object Run(Func<object> work, int timeoutMs = 20000)
        {
            var job = new Job { Work = work };
            lock (queue)
            {
                queue.Enqueue(job);
            }
            if (!job.Done.Wait(timeoutMs))
            {
                // Either we cancel it before the main thread claims it (then it never runs, so a retry can't
                // double its effect), or it is already running and we wait for it to finish.
                if (Interlocked.CompareExchange(ref job.State, Cancelled, Queued) == Queued)
                {
                    throw new TimeoutException("The game's main thread did not get to the request in time (loading, paused or stuck?). It was cancelled and did not run.");
                }
                job.Done.Wait();
            }
            if (job.Error != null)
            {
                throw job.Error;
            }
            return job.Result;
        }

        public static void Pump()
        {
            // Bound the work per frame so a burst of requests can't stall the game.
            for (int i = 0; i < 16; i++)
            {
                Job job;
                lock (queue)
                {
                    if (queue.Count == 0)
                    {
                        return;
                    }
                    job = queue.Dequeue();
                }
                if (Interlocked.CompareExchange(ref job.State, Running, Queued) != Queued)
                {
                    continue;
                }
                try
                {
                    job.Result = job.Work();
                }
                catch (Exception e)
                {
                    job.Error = e;
                }
                job.Done.Set();
            }
        }
    }
}
